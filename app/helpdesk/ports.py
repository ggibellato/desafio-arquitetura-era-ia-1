from collections.abc import Iterator
from datetime import date
from typing import Protocol


class ModelUnavailable(Exception):
    """Nenhum modelo pôde atender a capacidade (a cadeia de fallback acabou).

    Faz parte do contrato da porta: quem implementa `TextGenerator` traduz as
    falhas do seu meio de acesso para esta exceção, e o ponto de composição a
    transforma numa falha explícita para o cliente.
    """

    def __init__(self, capability: str):
        super().__init__(f"nenhum modelo disponível para a capacidade '{capability}'")
        self.capability = capability


class TextGenerator(Protocol):
    """O que as features precisam de um modelo: gerar texto para uma tarefa.

    `capability` é o nome lógico da capacidade no gateway (ex.: "ticket-classification").
    Quem implementa decide como chegar ao modelo; as features não sabem qual é.
    Quando nenhum modelo consegue responder, levanta `ModelUnavailable`.
    """

    def complete(self, capability: str, task: str, content: str) -> str: ...


class TextStreamer(Protocol):
    """O que uma feature de texto longo precisa: o texto aos poucos, assim que é gerado.

    Cada item é um trecho do texto, na ordem. Se nenhum modelo responder antes do
    primeiro trecho, ou se a geração for interrompida no meio, levanta
    `ModelUnavailable` durante a iteração.
    """

    def stream(self, capability: str, task: str, content: str) -> Iterator[str]: ...


class TicketSource(Protocol):
    """O que o relatório precisa da base de tickets: os tickets de um período.

    Cada ticket é um dict com pelo menos `id`, `text` e `created_at`. Quem
    implementa decide de onde eles vêm (arquivo, banco, API); o relatório não sabe.
    """

    def in_period(self, start: date, end: date) -> list[dict]: ...
