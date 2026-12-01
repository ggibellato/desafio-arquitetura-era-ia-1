"""F3 Relatório de temas: POST /reports/topics.

Na v1 o relatório é síncrono. O mês inteiro passa dos 30 s da borda (504),
então a suíte fixa um período que a v1 consegue responder: um dia
(137 tickets, um lote) e um período sem tickets.
"""

from conftest import assert_json, esperado

ROTA = "/reports/topics"


def test_relatorio_de_um_dia(api):
    resposta = api.post(ROTA, json={"start": "2026-08-01", "end": "2026-08-01"})
    assert_json(resposta, 200, esperado("f3_relatorio_2026-08-01.json"))


def test_relatorio_de_periodo_sem_tickets(api):
    resposta = api.post(ROTA, json={"start": "2026-09-01", "end": "2026-09-01"})
    assert_json(resposta, 200, {"start": "2026-09-01", "end": "2026-09-01", "total_tickets": 0, "topics": []})


def test_erro_periodo_invertido(api):
    resposta = api.post(ROTA, json={"start": "2026-08-31", "end": "2026-08-01"})
    assert_json(resposta, 422, {"detail": "A data inicial é posterior à data final"})


def test_erro_data_invalida(api):
    resposta = api.post(ROTA, json={"start": "agosto", "end": "2026-08-01"})
    assert_json(resposta, 422, {"detail": [{
        "type": "date_from_datetime_parsing", "loc": ["body", "start"],
        "msg": "Input should be a valid date or datetime, input is too short",
        "input": "agosto", "ctx": {"error": "input is too short"},
    }]})
