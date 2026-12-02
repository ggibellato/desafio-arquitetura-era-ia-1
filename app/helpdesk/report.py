import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed

from fastapi import HTTPException

from .ports import TextGenerator, TicketSource
from .schemas import PeriodInput, Topic, TopicsReport

CAPABILITY = "topics-report"
# O mês inteiro não cabe numa chamada: quantos tickets vão em cada lote.
TICKETS_PER_CALL = 150
# Quantos lotes rodam ao mesmo tempo (ADR 0011): o mês (34 lotes de ~10 s) leva
# ~1,5 min em vez de ~6 min, com no máximo 4 chamadas simultâneas ao gateway.
PARALLEL_BATCHES = 4


def validate(period: PeriodInput) -> None:
    """Erros de entrada continuam síncronos: respondidos na hora, antes de aceitar a tarefa."""
    if period.start > period.end:
        raise HTTPException(status_code=422, detail="A data inicial é posterior à data final")


def topics(period: PeriodInput, generator: TextGenerator, source: TicketSource,
           progress: Callable[[int, int], None]) -> TopicsReport:
    selected = source.in_period(period.start, period.end)
    batches = [selected[first:first + TICKETS_PER_CALL] for first in range(0, len(selected), TICKETS_PER_CALL)]
    progress(0, len(selected))

    def run(batch: list[dict]) -> list[dict]:
        content = "\n".join(f"[{t['id']}] {t['text']}" for t in batch)
        return json.loads(generator.complete(CAPABILITY, "topics", content))["topics"]

    # Os lotes rodam em paralelo, mas são agregados na ordem original: o mesmo período
    # dá sempre o mesmo relatório (contagens e os 3 primeiros exemplos de cada tema).
    answers: list[list[dict] | None] = [None] * len(batches)
    done = 0
    with ThreadPoolExecutor(max_workers=PARALLEL_BATCHES, thread_name_prefix="batch") as pool:
        futures = {pool.submit(run, batch): index for index, batch in enumerate(batches)}
        try:
            for future in as_completed(futures):
                answers[futures[future]] = future.result()  # a 1ª falha interrompe o relatório
                done += len(batches[futures[future]])
                progress(done, len(selected))
        except Exception:
            pool.shutdown(wait=False, cancel_futures=True)  # não começa os lotes que faltam
            raise

    totals: dict[str, dict] = {}
    for answer in answers:
        for item in answer:
            current = totals.setdefault(item["topic"], {"count": 0, "examples": []})
            current["count"] += item["count"]
            current["examples"] = (current["examples"] + item["examples"])[:3]

    items = [Topic(topic=name, **data) for name, data in totals.items()]
    items.sort(key=lambda t: (-t.count, t.topic))
    return TopicsReport(start=period.start, end=period.end, total_tickets=len(selected), topics=items)
