"""F2 em streaming (Server-Sent Events): tempo do primeiro trecho, fim, erro no meio e fallback (docs/adr/0009, 0010)."""

import json
import time

TICKET = {"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}
FALHA_EXPLICITA = {"detail": "Nenhum modelo de IA disponível para atender o pedido agora. Tente novamente em instantes."}


def sugerir(api) -> tuple[int, str, list[tuple[float, str, dict]], float]:
    """Faz o POST em streaming e devolve (status, content-type, [(instante, evento, dados)], total)."""
    eventos, inicio = [], time.monotonic()
    with api.stream("POST", "/tickets/reply-suggestion", json=TICKET) as resposta:
        nome = "message"
        for linha in resposta.iter_lines():
            if linha.startswith("event: "):
                nome = linha[len("event: "):]
            elif linha.startswith("data: "):
                eventos.append((time.monotonic() - inicio, nome, json.loads(linha[len("data: "):])))
                nome = "message"
        if resposta.status_code != 200:
            resposta.read()
        return resposta.status_code, resposta.headers.get("content-type", ""), eventos, time.monotonic() - inicio


def test_primeiro_trecho_em_ate_1_5_s_e_antes_da_metade(api, provider):
    status, tipo, eventos, total = sugerir(api)
    assert status == 200
    assert tipo.startswith("text/event-stream")
    trechos = [(t, d["chunk"]) for t, nome, d in eventos if nome == "message"]
    assert trechos[0][0] <= 1.5
    assert trechos[0][0] < total / 2
    assert len({round(t, 1) for t, _ in trechos}) >= 10        # chega aos poucos, não em bloco
    assert eventos[-1][1:] == ("end", {"ticket_id": "TK-00042"})


def test_erro_no_meio_do_stream_vira_evento_error(api, provider):
    provider.falha("anthropic", "claude-fake-large", "midstream_error")
    status, _, eventos, _ = sugerir(api)
    assert status == 200                                         # o status já tinha saído
    assert any(nome == "message" for _, nome, _ in eventos)      # parte do texto chegou
    assert eventos[-1][1:] == ("error", {"ticket_id": "TK-00042", "message": "A geração foi interrompida"})


def test_primario_travado_cai_para_o_fallback_sem_504(api, provider):
    provider.falha("anthropic", "claude-fake-large", "timeout")
    status, _, eventos, _ = sugerir(api)
    assert status == 200
    assert eventos[0][0] <= 15
    assert eventos[-1][1] == "end"
    assert provider.chamadas("suggest")[-1]["model"] == "gpt-fake-large"


def test_sem_large_o_stream_vem_do_mini(api, provider):
    provider.falha("openai", "gpt-fake-large", "error_500")
    provider.falha("anthropic", "claude-fake-large", "error_500")
    status, _, eventos, _ = sugerir(api)
    assert status == 200
    assert eventos[-1][1] == "end"
    assert provider.chamadas("suggest")[-1]["model"] == "claude-fake-mini"


def test_sem_modelo_nenhum_falha_explicitamente_antes_do_stream(api, provider):
    provider.falha("openai", "", "error_500")
    provider.falha("anthropic", "", "error_500")
    resposta = api.post("/tickets/reply-suggestion", json=TICKET)
    assert resposta.status_code == 503
    assert resposta.json() == FALHA_EXPLICITA
