"""Cria (ou atualiza) as chaves virtuais do gateway, sem passo manual.

Roda no serviço `gateway-init` do compose, uma vez por subida, depois que o
gateway fica saudável. Usa a chave mestra só aqui; a aplicação recebe a chave
virtual dela. Idempotente: a chave que não existe é criada com o valor fixo do
.env; a que já existe tem os limites reaplicados (este arquivo é a fonte da
verdade dos limites).

Decisões: docs/adr/0004 (governança), 0006 (inicializador), 0007 (teto de gasto).
Só biblioteca padrão.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request

GATEWAY = os.environ["GATEWAY_URL"]
MASTER = os.environ["LITELLM_MASTER_KEY"]
CAPABILITIES = ["ticket-classification", "reply-suggestion", "topics-report", "order-extraction"]

KEYS = [
    {
        # Chave do helpdesk: teto de gasto mensal e limite de requisições folgado.
        "key": os.environ["HELPDESK_GATEWAY_KEY"],
        "key_alias": "helpdesk-app",
        "models": CAPABILITIES,
        "max_budget": 50.0,          # US$ por período
        "budget_duration": "30d",
        "rpm_limit": 600,
    },
    {
        # Roteiro de governança: orçamento menor que o custo de uma classificação
        # (~US$ 0,00016), para a recusa aparecer logo.
        "key": os.environ["GOVERNANCE_BUDGET_KEY"],
        "key_alias": "roteiro-orcamento",
        "models": ["ticket-classification"],
        "max_budget": 0.0001,
    },
    {
        # Roteiro de governança: 2 requisições por minuto.
        "key": os.environ["GOVERNANCE_RPM_KEY"],
        "key_alias": "roteiro-limite",
        "models": ["ticket-classification"],
        "rpm_limit": 2,
    },
]


def call(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(GATEWAY + path, data=data, method=method,
                                 headers={"Authorization": f"Bearer {MASTER}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


def wait_for_database(limit: float = 180) -> None:
    """O gateway fica 'vivo' antes de o banco estar pronto; espera a prontidão do banco."""
    start = time.time()
    while time.time() - start < limit:
        try:
            status, body = call("GET", "/health/readiness")
            if status == 200 and body.get("db") == "connected":
                return
        except OSError:
            pass
        time.sleep(2)
    sys.exit("gateway sem banco conectado depois de %ds" % limit)


def main() -> None:
    wait_for_database()
    for spec in KEYS:
        status, _ = call("GET", "/key/info?key=" + spec["key"])
        if status == 200:
            action, (status, body) = "atualizada", call("POST", "/key/update", spec)
        else:
            action, (status, body) = "criada", call("POST", "/key/generate", spec)
        if status != 200:
            sys.exit(f"falha com a chave {spec['key_alias']}: {status} {body}")
        limits = {k: spec[k] for k in ("max_budget", "budget_duration", "rpm_limit") if k in spec}
        print(f"chave {spec['key_alias']} {action}: {limits}", flush=True)


if __name__ == "__main__":
    main()
