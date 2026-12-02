"""Testes do contrato da `main` (modos de execução, falha explícita, fallback).

A suíte de caracterização (`tests/characterization/`) é o registro do contrato
antigo e continua igual entre as tags `v1-coupled` e `v2-decoupled`. Estes
testes cobrem o que a `main` acrescentou ou mudou, sempre pela borda, e usam
os endpoints `/admin` do provider simulado para provocar falhas.

- HELPDESK_URL: onde está o helpdesk (padrão: a borda, http://localhost:8000)
- PROVIDER_URL: onde está o provider simulado (padrão: http://localhost:8090)

Pré-requisito: `docker compose up -d --build --wait`.
"""

import os
import time

import httpx
import pytest

HELPDESK_URL = os.environ.get("HELPDESK_URL", "http://localhost:8000")
PROVIDER_URL = os.environ.get("PROVIDER_URL", "http://localhost:8090")


@pytest.fixture
def provider():
    """Provider simulado zerado antes e depois de cada teste."""
    with httpx.Client(base_url=PROVIDER_URL, timeout=10) as cliente:
        cliente.post("/admin/reset").raise_for_status()

        class Provider:
            def falha(self, provider: str, model: str, mode: str) -> None:
                """Liga um modo de falha; com `model` vazio, vale para o provider inteiro."""
                corpo = {"provider": provider, "mode": mode} | ({"model": model} if model else {})
                cliente.post("/admin/failures", json=corpo).raise_for_status()

            def chamadas(self, task: str) -> list[dict]:
                """Chamadas registradas de uma tarefa, da mais antiga para a mais nova."""
                registro = cliente.get("/admin/calls", params={"last": 200}).json()
                return [c for c in reversed(registro) if c["task"] == task]

        yield Provider()
        cliente.post("/admin/reset").raise_for_status()


@pytest.fixture(scope="session")
def api():
    with httpx.Client(base_url=HELPDESK_URL, timeout=60) as cliente:
        yield cliente


@pytest.fixture
def cronometro():
    """Mede uma chamada: devolve (resposta, segundos)."""
    def medir(funcao, *args, **kwargs):
        inicio = time.monotonic()
        resposta = funcao(*args, **kwargs)
        return resposta, time.monotonic() - inicio
    return medir
