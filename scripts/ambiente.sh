#!/usr/bin/env bash
# Atalhos para operar o ambiente do helpdesk (borda, app e provider simulado).
#
# Uso (da raiz do repositório ou de qualquer pasta):
#   scripts/ambiente.sh subir                        cria .env (se faltar) e sobe tudo com --build --wait
#   scripts/ambiente.sh status                       serviços, portas e saúde da borda e do provider
#   scripts/ambiente.sh parar                        docker compose down (mantém volumes)
#   scripts/ambiente.sh reset                        provider volta ao modo normal e limpa /admin/calls
#   scripts/ambiente.sh calls [N]                    últimas N chamadas do /admin/calls (padrão 20)
#   scripts/ambiente.sh falha PROVIDER MODO [MODELO] liga um modo de falha no provider simulado
#                                                    ex.: scripts/ambiente.sh falha openai error_500 gpt-fake-large
#   scripts/ambiente.sh logs [SERVIÇO]               últimas linhas de log (padrão: app)
#
# "subir" é só um atalho para o comando oficial:
#   cp .env.example .env && docker compose up -d --build --wait
# Requer: bash, docker compose v2 e curl. python3 é opcional (formata o /admin/calls).

set -euo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BORDA="${BORDA_URL:-http://localhost:8000}"
PROVIDER="${PROVIDER_URL:-http://localhost:8090}"
cd "$RAIZ"

uso() { sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; }

saude() {
  local nome="$1" url="$2" codigo
  codigo="$(curl -s -o /dev/null -w '%{http_code}' -m 5 "$url" || true)"
  printf '%-9s %-35s -> %s\n' "$nome" "$url" "${codigo:-sem resposta}"
  [[ "$codigo" == "200" ]]
}

status() {
  docker compose ps --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}'
  echo
  local ok=0
  saude borda "$BORDA/health" || ok=1
  saude provider "$PROVIDER/health" || ok=1
  return "$ok"
}

subir() {
  if [[ ! -f .env ]]; then
    cp .env.example .env
    echo "· .env criado a partir de .env.example"
  fi
  docker compose up -d --build --wait
  status
}

calls() {
  local n="${1:-20}" json
  json="$(curl -s -m 10 "$PROVIDER/admin/calls?last=$n")"
  if command -v python3 >/dev/null 2>&1; then
    python3 - "$json" <<'PY'
import json, sys
dados = json.loads(sys.argv[1])
colunas = [("ts", 12), ("provider", 9), ("model", 18), ("task", 8), ("stream", 6),
           ("status", 6), ("input_tokens", 12), ("output_tokens", 13), ("duration_ms", 11)]
print(" ".join(nome.ljust(largura) for nome, largura in colunas))
for c in reversed(dados):
    valores = [str(c.get("ts"))[11:23]] + [str(c.get(nome)) for nome, _ in colunas[1:]]
    print(" ".join(v.ljust(largura) for v, (_, largura) in zip(valores, colunas)))
print(f"({len(dados)} registro(s), do mais antigo para o mais recente)")
PY
  else
    echo "$json"
  fi
}

falha() {
  [[ $# -ge 2 ]] || { uso; exit 2; }
  local corpo
  if [[ -n "${3:-}" ]]; then
    corpo="{\"provider\": \"$1\", \"model\": \"$3\", \"mode\": \"$2\"}"
  else
    corpo="{\"provider\": \"$1\", \"mode\": \"$2\"}"
  fi
  curl -s -X POST "$PROVIDER/admin/failures" -H "Content-Type: application/json" -d "$corpo"
  echo
}

case "${1:-}" in
  subir)  subir ;;
  status) status ;;
  parar)  docker compose down ;;
  reset)  curl -s -X POST "$PROVIDER/admin/reset"; echo ;;
  calls)  shift; calls "$@" ;;
  falha)  shift; falha "$@" ;;
  logs)   docker compose logs --tail 60 "${2:-app}" ;;
  ""|-h|--help|ajuda) uso ;;
  *) uso; exit 2 ;;
esac
