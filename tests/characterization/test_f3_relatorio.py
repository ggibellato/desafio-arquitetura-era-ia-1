"""F3 Relatório de temas: POST /reports/topics.

Na v1 o relatório era síncrono, e o mês inteiro passava dos 30 s da borda (504).
Na `main` a F3 passou a assíncrona (docs/adr/0010, 0011): o pedido é aceito com
`202`, a URL de status responde até o relatório ficar pronto e então redireciona
(`303`) para o resultado. A caracterização continua fixando o mesmo relatório (o
golden da v1, de um dia) e o período sem tickets; erros de entrada seguem síncronos.
Tempo, progresso e falha ficam em tests/main.
"""

import time

from conftest import assert_json, esperado

ROTA = "/reports/topics"


def relatorio(api, periodo: dict, limite: float = 120) -> dict:
    """Pede o relatório, acompanha o status no ritmo do Retry-After e devolve o resultado."""
    pedido = api.post(ROTA, json=periodo)
    assert pedido.status_code == 202, pedido.text
    status_url, espera = pedido.headers["location"], int(pedido.headers["retry-after"])
    inicio = time.monotonic()
    while time.monotonic() - inicio < limite:
        status = api.get(status_url, follow_redirects=False)
        if status.status_code == 303:
            resultado = api.get(status.headers["location"])
            assert resultado.status_code == 200
            return resultado.json()
        assert status.status_code == 200 and status.json()["state"] in ("pending", "running"), status.text
        time.sleep(min(espera, 2))
    raise AssertionError(f"relatório não ficou pronto em {limite} s")


def test_relatorio_de_um_dia(api):
    assert relatorio(api, {"start": "2026-08-01", "end": "2026-08-01"}) == esperado("f3_relatorio_2026-08-01.json")


def test_relatorio_de_periodo_sem_tickets(api):
    assert relatorio(api, {"start": "2026-09-01", "end": "2026-09-01"}) == {
        "start": "2026-09-01", "end": "2026-09-01", "total_tickets": 0, "topics": []}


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
