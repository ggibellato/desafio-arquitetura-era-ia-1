import json
import os
from collections.abc import Iterator

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse

from . import classification, extraction, report, suggestion
from .adapters.gateway import GatewayTextGenerator
from .adapters.memory_tasks import InMemoryTaskRunner
from .ports import ModelUnavailable
from .schemas import Classification, OrderData, PeriodInput, TicketInput
from .tickets import JsonlTicketSource

# Ponto de composição: o único lugar que lê o ambiente e conhece os adaptadores
# concretos (gateway e arquivo de tickets). As features recebem as portas prontas.

# Prazo total de cada chamada ao gateway, do lado da aplicação (ADR 0008, ADR 0010).
# F1 e F4 são síncronas e têm de responder, com sucesso ou erro explícito, em até
# 15 s mesmo com o provider travado. 12 s na aplicação viram ~13 s pela borda
# (borda, rede e requisição somam ~1 s; medido 14,9 s com um prazo de 14 s),
# sem depender de como o gateway percorre a cadeia de fallback.
SYNC_TIMEOUT_SECONDS = 12.0
# F2 e F3 têm geração longa; abaixo dos 30 s da borda. Na F2, em streaming, vale para
# cada leitura (o tempo sem receber nenhum trecho), e não para a geração inteira.
LONG_TIMEOUT_SECONDS = 25.0
# Limite de tokens de saída por chamada, o mesmo que a v1 usava (F2, F3).
MAX_OUTPUT_TOKENS = 2000
# Onde o volume ./data é montado no container do app (compose.yaml).
TICKETS_FILE = "/data/tickets.jsonl"
# F3 assíncrona (ADR 0011): quantos relatórios rodam ao mesmo tempo e de quanto em
# quanto tempo o cliente deve consultar o status.
MAX_REPORT_TASKS = 2
RETRY_AFTER_SECONDS = 5


def gateway_generator(timeout: float) -> GatewayTextGenerator:
    return GatewayTextGenerator(
        base_url=os.environ["GATEWAY_URL"],
        api_key=os.environ["GATEWAY_API_KEY"],
        timeout=timeout,
        max_output_tokens=MAX_OUTPUT_TOKENS,
    )


sync_generator = gateway_generator(SYNC_TIMEOUT_SECONDS)    # F1, F4
long_generator = gateway_generator(LONG_TIMEOUT_SECONDS)    # F2, F3
ticket_source = JsonlTicketSource(TICKETS_FILE)
report_tasks = InMemoryTaskRunner(MAX_REPORT_TASKS)

app = FastAPI(title="Helpdesk")


@app.exception_handler(ModelUnavailable)
def model_unavailable(request: Request, error: ModelUnavailable) -> JSONResponse:
    # Falha explícita (ADR 0009): nenhum modelo pôde responder, nem o fraco onde ele
    # existe. 503 porque é indisponibilidade temporária; o corpo segue o formato
    # {"detail": ...} que a aplicação já usa nos outros erros.
    return JSONResponse(status_code=503, content={
        "detail": "Nenhum modelo de IA disponível para atender o pedido agora. Tente novamente em instantes."})


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/tickets/classification")
def classify_ticket(ticket: TicketInput) -> Classification:
    return classification.classify(ticket, sync_generator)


def sse(dados: dict, evento: str | None = None) -> str:
    """Um evento Server-Sent Events (EXERCICIO.md, Contratos sugeridos)."""
    linha = json.dumps(dados, ensure_ascii=False)
    return (f"event: {evento}\n" if evento else "") + f"data: {linha}\n\n"


@app.post("/tickets/reply-suggestion")
def suggest_reply(ticket: TicketInput) -> StreamingResponse:
    # Streaming (ADR 0010). O primeiro trecho é buscado ANTES de responder: se nenhum
    # modelo responder, ainda dá para devolver 503 (ADR 0009). Depois que o 200 saiu,
    # um erro só pode ir dentro do stream, como `event: error`.
    trechos = suggestion.suggest(ticket, long_generator)
    primeiro = next(trechos, None)  # ModelUnavailable aqui vira 503 pelo handler

    def eventos() -> Iterator[str]:
        if primeiro is not None:
            yield sse({"chunk": primeiro})
        try:
            for trecho in trechos:
                yield sse({"chunk": trecho})
        except ModelUnavailable:
            yield sse({"ticket_id": ticket.ticket_id, "message": "A geração foi interrompida"}, "error")
            return
        yield sse({"ticket_id": ticket.ticket_id}, "end")

    # X-Accel-Buffering: a borda (nginx, que não pode ser alterada) acumula a resposta
    # por padrão; este header desliga o buffer só nesta resposta.
    return StreamingResponse(eventos(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/tickets/extraction")
def extract_order_data(ticket: TicketInput) -> OrderData:
    return extraction.extract(ticket, sync_generator)


@app.post("/reports/topics", status_code=202)
def request_topics_report(period: PeriodInput) -> Response:
    # Asynchronous Request-Reply (ADR 0010, ADR 0011): aceita na hora e processa
    # fora da requisição. Erros de entrada continuam síncronos (422).
    report.validate(period)

    def work(progress) -> dict:
        return report.topics(period, long_generator, ticket_source, progress).model_dump(mode="json")

    task_id = report_tasks.submit(work)
    return Response(status_code=202, headers={"Location": f"/reports/topics/status/{task_id}",
                                              "Retry-After": str(RETRY_AFTER_SECONDS)})


@app.get("/reports/topics/status/{task_id}", response_model=None)
def topics_report_status(task_id: str) -> JSONResponse | RedirectResponse:
    task = report_tasks.get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Tarefa não encontrada")
    if task["state"] == "done":
        return RedirectResponse(f"/reports/topics/{task_id}", status_code=303)
    body = {"state": task["state"]}
    if task["total"] is not None:
        body["progress"] = f"{task['done']}/{task['total']}"
    if task["state"] == "failed":
        body["reason"] = task["reason"]
    return JSONResponse(body, headers={"Retry-After": str(RETRY_AFTER_SECONDS)} if task["state"] != "failed" else None)


@app.get("/reports/topics/{task_id}")
def topics_report_result(task_id: str) -> dict:
    task = report_tasks.get(task_id)
    if task is None or task["state"] != "done":
        raise HTTPException(status_code=404, detail="Relatório não encontrado ou ainda não pronto")
    return task["result"]
