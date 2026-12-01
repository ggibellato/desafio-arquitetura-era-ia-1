"""F2 Sugerir resposta: POST /tickets/reply-suggestion.

Na v1 a resposta é síncrona: um único JSON com o texto inteiro.
"""

from conftest import TICKET_ENUNCIADO, assert_json, esperado

ROTA = "/tickets/reply-suggestion"


def test_sugere_a_resposta_completa(api):
    resposta = api.post(ROTA, json=TICKET_ENUNCIADO)
    assert_json(resposta, 200, esperado("f2_sugestao_tk00042.json"))


def test_erro_texto_vazio(api):
    resposta = api.post(ROTA, json={"ticket_id": "TK-1", "text": ""})
    assert_json(resposta, 422, {"detail": [{
        "type": "string_too_short", "loc": ["body", "text"],
        "msg": "String should have at least 1 character", "input": "", "ctx": {"min_length": 1},
    }]})
