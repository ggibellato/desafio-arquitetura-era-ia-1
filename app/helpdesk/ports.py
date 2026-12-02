from datetime import date
from typing import Protocol


class TextGenerator(Protocol):
    """O que as features precisam de um modelo: gerar texto para uma tarefa.

    `capability` é o nome lógico da capacidade no gateway (ex.: "ticket-classification").
    Quem implementa decide como chegar ao modelo; as features não sabem qual é.
    """

    def complete(self, capability: str, task: str, content: str) -> str: ...


class TicketSource(Protocol):
    """O que o relatório precisa da base de tickets: os tickets de um período.

    Cada ticket é um dict com pelo menos `id`, `text` e `created_at`. Quem
    implementa decide de onde eles vêm (arquivo, banco, API); o relatório não sabe.
    """

    def in_period(self, start: date, end: date) -> list[dict]: ...
