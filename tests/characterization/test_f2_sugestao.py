"""F2 Sugerir resposta: POST /tickets/reply-suggestion.

Na v1 a resposta era síncrona: um único JSON com o texto inteiro. Na `main` a F2
passou a streaming (docs/adr/0010): o mesmo texto chega em trechos, por
Server-Sent Events. A caracterização continua fixando o texto (o golden da v1);
só a forma de entrega mudou. Tempo e erros do stream ficam em tests/main.
"""

import json

from conftest import TICKET_ENUNCIADO, esperado

ROTA = "/tickets/reply-suggestion"


def eventos_sse(corpo: str) -> list[tuple[str, dict]]:
    """[(nome do evento, dados em JSON)] de um corpo text/event-stream."""
    eventos = []
    for bloco in corpo.strip().split("\n\n"):
        nome, dados = "message", ""
        for linha in bloco.split("\n"):
            if linha.startswith("event: "):
                nome = linha[len("event: "):]
            elif linha.startswith("data: "):
                dados = linha[len("data: "):]
        eventos.append((nome, json.loads(dados)))
    return eventos


def test_sugere_a_resposta_completa(api):
    resposta = api.post(ROTA, json=TICKET_ENUNCIADO)
    assert resposta.status_code == 200, resposta.text
    assert resposta.headers["content-type"].startswith("text/event-stream")
    eventos = eventos_sse(resposta.text)
    texto = "".join(dados["chunk"] for nome, dados in eventos if nome == "message")
    golden = esperado("f2_sugestao_tk00042.json")
    assert texto == golden["suggestion"]
    assert eventos[-1] == ("end", {"ticket_id": golden["ticket_id"]})


def test_erro_texto_vazio(api):
    resposta = api.post(ROTA, json={"ticket_id": "TK-1", "text": ""})
    assert resposta.status_code == 422
    assert resposta.headers["content-type"] == "application/json"
    assert resposta.json() == {"detail": [{
        "type": "string_too_short", "loc": ["body", "text"],
        "msg": "String should have at least 1 character", "input": "", "ctx": {"min_length": 1},
    }]}
