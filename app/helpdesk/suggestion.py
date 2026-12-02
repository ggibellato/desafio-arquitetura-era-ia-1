from collections.abc import Iterator

from .ports import TextStreamer
from .schemas import TicketInput

CAPABILITY = "reply-suggestion"


def suggest(ticket: TicketInput, streamer: TextStreamer) -> Iterator[str]:
    """A sugestão de resposta, trecho a trecho, na ordem em que o modelo gera (ADR 0010)."""
    return streamer.stream(CAPABILITY, "suggest", ticket.text)
