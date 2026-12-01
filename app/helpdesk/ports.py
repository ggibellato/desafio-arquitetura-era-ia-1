from typing import Protocol


class TextGenerator(Protocol):
    """O que as features precisam de um modelo: gerar texto para uma tarefa.

    `capability` é o nome lógico da capacidade no gateway (ex.: "ticket-classification").
    Quem implementa decide como chegar ao modelo; as features não sabem qual é.
    """

    def complete(self, capability: str, task: str, content: str) -> str: ...
