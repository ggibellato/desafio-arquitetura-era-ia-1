"""F1 e F4 síncronas: orçamento de latência, fallback e falha explícita (docs/adr/0008, 0009, 0010)."""

TICKET = {"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}
CLASSIFICACAO = {"ticket_id": "TK-00042", "category": "delivery", "priority": "high"}
EXTRACAO = {"ticket_id": "TK-00042", "order_number": "#481516", "product": None}
FALHA_EXPLICITA = {"detail": "Nenhum modelo de IA disponível para atender o pedido agora. Tente novamente em instantes."}


def test_f1_completa_em_ate_3_s(api, provider, cronometro):
    # Cinco chamadas e a mediana: o provider simulado segura ~1 resposta em 30 por
    # ~2,4 s (cauda documentada no ADR 0010); uma chamada isolada mediria a pausa dele.
    tempos = []
    for _ in range(5):
        resposta, segundos = cronometro(api.post, "/tickets/classification", json=TICKET)
        assert resposta.status_code == 200
        assert resposta.json() == CLASSIFICACAO
        assert segundos <= 15
        tempos.append(segundos)
    assert sorted(tempos)[2] <= 3


def test_f1_com_primario_travado_responde_pelo_fallback_em_ate_15_s(api, provider, cronometro):
    provider.falha("openai", "gpt-fake-large", "timeout")
    resposta, segundos = cronometro(api.post, "/tickets/classification", json=TICKET)
    assert resposta.status_code == 200
    assert resposta.json() == CLASSIFICACAO
    assert segundos <= 15
    assert provider.chamadas("classify")[-1]["model"] == "claude-fake-large"


def test_f4_com_primario_travado_responde_pelo_fallback_em_ate_15_s(api, provider, cronometro):
    provider.falha("openai", "gpt-fake-large", "timeout")
    resposta, segundos = cronometro(api.post, "/tickets/extraction", json=TICKET)
    assert resposta.status_code == 200
    assert resposta.json() == EXTRACAO
    assert segundos <= 15


def test_f1_sem_large_cai_para_o_mini(api, provider):
    provider.falha("openai", "gpt-fake-large", "error_500")
    provider.falha("anthropic", "claude-fake-large", "error_500")
    resposta = api.post("/tickets/classification", json=TICKET)
    assert resposta.status_code == 200
    assert resposta.json() == CLASSIFICACAO
    chamadas = provider.chamadas("classify")
    assert chamadas[-1]["model"] == "gpt-fake-mini" and chamadas[-1]["status"] == 200


def test_f4_sem_large_falha_explicitamente_sem_chamar_mini(api, provider, cronometro):
    provider.falha("openai", "gpt-fake-large", "error_500")
    provider.falha("anthropic", "claude-fake-large", "error_500")
    resposta, segundos = cronometro(api.post, "/tickets/extraction", json=TICKET)
    assert resposta.status_code == 503
    assert resposta.headers["content-type"] == "application/json"
    assert resposta.json() == FALHA_EXPLICITA
    assert segundos <= 15
    assert not [c for c in provider.chamadas("extract") if c["model"].endswith("-mini")]


def test_f4_com_os_dois_large_travados_falha_explicitamente_em_ate_15_s(api, provider, cronometro):
    provider.falha("openai", "gpt-fake-large", "timeout")
    provider.falha("anthropic", "claude-fake-large", "timeout")
    resposta, segundos = cronometro(api.post, "/tickets/extraction", json=TICKET)
    assert resposta.status_code == 503
    assert resposta.json() == FALHA_EXPLICITA
    assert segundos <= 15
