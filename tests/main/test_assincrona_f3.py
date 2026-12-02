"""F3 assíncrona (Asynchronous Request-Reply): aceite, status, resultado e falha (docs/adr/0009, 0010, 0011)."""

import time

MES = {"start": "2026-08-01", "end": "2026-08-31"}
FALHA = "Nenhum modelo de IA disponível para gerar o relatório. Peça de novo em instantes."


def acompanhar(api, status_url: str, limite: float, intervalo: float) -> tuple[str, list[dict], dict | None]:
    """Consulta o status até 303 ou failed: (fim, corpos vistos, resposta final)."""
    vistos, inicio = [], time.monotonic()
    while time.monotonic() - inicio < limite:
        status = api.get(status_url, follow_redirects=False)
        if status.status_code == 303:
            return "done", vistos, status
        assert status.status_code == 200, status.text
        vistos.append(status.json())
        if vistos[-1]["state"] == "failed":
            return "failed", vistos, status
        time.sleep(intervalo)
    return "tempo esgotado", vistos, None


def test_mes_aceito_em_ate_1_s_e_relatorio_com_5000_tickets(api, provider, cronometro):
    pedido, segundos = cronometro(api.post, "/reports/topics", json=MES)
    assert pedido.status_code == 202
    assert segundos <= 1
    assert pedido.headers["location"].startswith("/reports/topics/status/")
    assert int(pedido.headers["retry-after"]) > 0

    fim, vistos, final = acompanhar(api, pedido.headers["location"], limite=600, intervalo=5)
    assert fim == "done"
    assert all(v["state"] in ("pending", "running") for v in vistos)
    assert any("progress" in v for v in vistos)
    resultado = api.get(final.headers["location"])
    assert resultado.status_code == 200
    assert resultado.json()["total_tickets"] == 5000
    assert len([c for c in provider.chamadas("topics") if c["status"] == 200]) == 34   # 5000 / 150


def test_providers_fora_a_tarefa_falha_com_motivo_em_ate_60_s(api, provider):
    provider.falha("openai", "", "error_500")
    provider.falha("anthropic", "", "error_500")
    inicio = time.monotonic()
    pedido = api.post("/reports/topics", json=MES)
    assert pedido.status_code == 202
    fim, vistos, _ = acompanhar(api, pedido.headers["location"], limite=75, intervalo=1)
    assert fim == "failed"
    assert time.monotonic() - inicio <= 60
    assert vistos[-1]["reason"] == FALHA
    assert not [c for c in provider.chamadas("topics") if c["model"].endswith("-mini")]   # sem modelo fraco na F3


def test_status_de_tarefa_desconhecida_e_404(api, provider):
    assert api.get("/reports/topics/status/nao-existe").status_code == 404
    assert api.get("/reports/topics/nao-existe").status_code == 404
