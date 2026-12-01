"""F1 Classificar ticket: POST /tickets/classification."""

import pytest

from conftest import TICKET_ENUNCIADO, assert_json

ROTA = "/tickets/classification"


@pytest.mark.parametrize(
    ("ticket", "category", "priority"),
    [
        (TICKET_ENUNCIADO, "delivery", "high"),
        ({"ticket_id": "TK-00265", "text": "Vocês têm loja física na minha cidade? Moro em Campinas"},
         "other", "medium"),
    ],
)
def test_classifica_o_ticket(api, ticket, category, priority):
    resposta = api.post(ROTA, json=ticket)
    assert_json(resposta, 200, {"ticket_id": ticket["ticket_id"], "category": category, "priority": priority})


def test_erro_sem_texto(api):
    resposta = api.post(ROTA, json={"ticket_id": "TK-1"})
    assert_json(resposta, 422, {"detail": [{
        "type": "missing", "loc": ["body", "text"], "msg": "Field required",
        "input": {"ticket_id": "TK-1"},
    }]})


def test_erro_ticket_id_vazio(api):
    resposta = api.post(ROTA, json={"ticket_id": "", "text": "oi"})
    assert_json(resposta, 422, {"detail": [{
        "type": "string_too_short", "loc": ["body", "ticket_id"],
        "msg": "String should have at least 1 character", "input": "", "ctx": {"min_length": 1},
    }]})


def test_erro_corpo_que_nao_e_json(api):
    resposta = api.post(ROTA, content=b"nao-e-json", headers={"Content-Type": "application/json"})
    assert_json(resposta, 422, {"detail": [{
        "type": "json_invalid", "loc": ["body", 0], "msg": "JSON decode error",
        "input": {}, "ctx": {"error": "Expecting value"},
    }]})
