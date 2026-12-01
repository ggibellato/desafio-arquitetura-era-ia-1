import os

from fastapi import FastAPI

from . import classification, extraction, report, suggestion
from .adapters.gateway import GatewayTextGenerator
from .schemas import (Classification, OrderData, PeriodInput, ReplySuggestion, TicketInput,
                      TopicsReport)

# Ponto de composição: o único lugar que conhece o adaptador concreto do gateway.
# Timeout explícito, abaixo dos 30 s da borda; o valor por feature é revisto na
# Etapa 12 (resiliência) e na Etapa 15 (orçamento de latência).
GATEWAY_TIMEOUT_SECONDS = 25.0

text_generator = GatewayTextGenerator(
    base_url=os.environ["GATEWAY_URL"],
    api_key=os.environ["GATEWAY_API_KEY"],
    timeout=GATEWAY_TIMEOUT_SECONDS,
)

app = FastAPI(title="Helpdesk")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/tickets/classification")
def classify_ticket(ticket: TicketInput) -> Classification:
    return classification.classify(ticket, text_generator)


@app.post("/tickets/reply-suggestion")
def suggest_reply(ticket: TicketInput) -> ReplySuggestion:
    return suggestion.suggest(ticket)


@app.post("/tickets/extraction")
def extract_order_data(ticket: TicketInput) -> OrderData:
    return extraction.extract(ticket)


@app.post("/reports/topics")
def topics_report(period: PeriodInput) -> TopicsReport:
    return report.topics(period)
