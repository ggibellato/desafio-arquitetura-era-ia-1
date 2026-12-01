"""Configuração da suíte de caracterização.

A suíte fixa o comportamento observado da aplicação recebida (tag `v1-coupled`)
pela API HTTP, sempre pela borda. Ela precisa ser idêntica nas tags
`v1-coupled` e `v2-decoupled`, por isso tudo o que pode variar de ambiente
fica em variáveis, e não no código:

- HELPDESK_URL: onde está o helpdesk (padrão: a borda, http://localhost:8000)
- PROVIDER_URL: onde está o provider simulado (padrão: http://localhost:8090)

Pré-requisito: `docker compose up -d --build --wait`.
"""

import json
import os
from pathlib import Path

import httpx
import pytest

HELPDESK_URL = os.environ.get("HELPDESK_URL", "http://localhost:8000")
PROVIDER_URL = os.environ.get("PROVIDER_URL", "http://localhost:8090")
ESPERADO = Path(__file__).parent / "esperado"

# O ticket do enunciado (exemplo dos contratos sugeridos).
TICKET_ENUNCIADO = {
    "ticket_id": "TK-00042",
    "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente",
}


@pytest.fixture(scope="session", autouse=True)
def provider_em_modo_normal():
    """Começa a sessão com o provider simulado no modo normal.

    Um modo de falha esquecido ligado faria a suíte falhar por um motivo que
    não é mudança de comportamento da aplicação.
    """
    resposta = httpx.post(f"{PROVIDER_URL}/admin/reset", timeout=10)
    resposta.raise_for_status()


@pytest.fixture(scope="session")
def api():
    """Cliente HTTP para o helpdesk. O timeout cobre a sugestão longa (~17 s na v1)."""
    with httpx.Client(base_url=HELPDESK_URL, timeout=60) as cliente:
        yield cliente


def esperado(nome: str) -> dict:
    """Resposta gravada da aplicação recebida (golden master)."""
    return json.loads((ESPERADO / nome).read_text(encoding="utf-8"))


def assert_json(resposta: httpx.Response, status: int, corpo: dict) -> None:
    """Fixa status, tipo de conteúdo e o corpo inteiro (campos e valores)."""
    assert resposta.status_code == status, resposta.text
    assert resposta.headers["content-type"] == "application/json"
    assert resposta.json() == corpo
