from .ports import TextGenerator
from .schemas import ReplySuggestion, TicketInput

CAPABILITY = "reply-suggestion"


def suggest(ticket: TicketInput, generator: TextGenerator) -> ReplySuggestion:
    text = generator.complete(CAPABILITY, "suggest", ticket.text)
    return ReplySuggestion(ticket_id=ticket.ticket_id, suggestion=text)
