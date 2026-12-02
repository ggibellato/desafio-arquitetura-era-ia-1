import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from . import classification, extraction, report, suggestion
from .adapters.gateway import GatewayTextGenerator
from .ports import ModelUnavailable
from .schemas import (Classification, OrderData, PeriodInput, ReplySuggestion, TicketInput,
                      TopicsReport)
from .tickets import JsonlTicketSource

# Ponto de composição: o único lugar que lê o ambiente e conhece os adaptadores
# concretos (gateway e arquivo de tickets). As features recebem as portas prontas.

# Timeout explícito, abaixo dos 30 s da borda; o valor por feature acompanha as
# decisões de resiliência e de orçamento de latência (docs/adr/).
GATEWAY_TIMEOUT_SECONDS = 25.0
# Limite de tokens de saída por chamada, o mesmo que a v1 usava (F2, F3).
MAX_OUTPUT_TOKENS = 2000
# Onde o volume ./data é montado no container do app (compose.yaml).
TICKETS_FILE = "/data/tickets.jsonl"

text_generator = GatewayTextGenerator(
    base_url=os.environ["GATEWAY_URL"],
    api_key=os.environ["GATEWAY_API_KEY"],
    timeout=GATEWAY_TIMEOUT_SECONDS,
    max_output_tokens=MAX_OUTPUT_TOKENS,
)
ticket_source = JsonlTicketSource(TICKETS_FILE)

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
    return classification.classify(ticket, text_generator)


@app.post("/tickets/reply-suggestion")
def suggest_reply(ticket: TicketInput) -> ReplySuggestion:
    return suggestion.suggest(ticket, text_generator)


@app.post("/tickets/extraction")
def extract_order_data(ticket: TicketInput) -> OrderData:
    return extraction.extract(ticket, text_generator)


@app.post("/reports/topics")
def topics_report(period: PeriodInput) -> TopicsReport:
    return report.topics(period, text_generator, ticket_source)
