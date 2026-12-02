"""Compara o modelo large com o mini em cada tarefa, direto no provider simulado.

É a evidência da política de fallback com modelo fraco (docs/adr/0009). Chama o
provider-fake pela porta publicada (localhost:8090), com a chave do .env, sem
passar pela aplicação nem pelo gateway. A saída do provider é determinística: rodar
de novo dá o mesmo resultado.

Uso, da raiz do repositório e com o ambiente no ar:
    python3 scripts/comparar_modelos.py            # resumo
    python3 scripts/comparar_modelos.py --json     # tudo, em JSON

Só biblioteca padrão. Leva cerca de 3 minutos (os large são lentos de propósito).
"""

import json
import random
import sys
import time
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PROVIDER = "http://localhost:8090"
AMOSTRA = 40          # tickets para classify e extract
SUGESTOES = 3         # tickets para suggest (o large leva ~16 s cada)
DIAS_RELATORIO = ("2026-08-03", "2026-08-12", "2026-08-21")


def chave() -> str:
    for linha in (RAIZ / ".env").read_text(encoding="utf-8").splitlines():
        if linha.startswith("FAKE_OPENAI_KEY="):
            return linha.split("=", 1)[1].strip()
    sys.exit("FAKE_OPENAI_KEY não encontrada no .env")


def gerar(modelo: str, tarefa: str, conteudo: str, key: str) -> tuple[str, float]:
    corpo = {"model": modelo, "messages": [{"role": "user", "content": f"TASK: {tarefa}\n{conteudo}"}]}
    req = urllib.request.Request(PROVIDER + "/openai/v1/chat/completions", data=json.dumps(corpo).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
    inicio = time.time()
    with urllib.request.urlopen(req, timeout=120) as r:
        texto = json.load(r)["choices"][0]["message"]["content"]
    return texto, round(time.time() - inicio, 2)


def main() -> None:
    key = chave()
    tickets = [json.loads(l) for l in (RAIZ / "data/tickets.jsonl").read_text(encoding="utf-8").splitlines()]
    random.seed(13)
    amostra = random.sample(tickets, AMOSTRA)
    res: dict[str, list] = {"classify": [], "extract": [], "suggest": [], "topics": []}
    for t in amostra:
        for tarefa in ("classify", "extract"):
            large, tl = gerar("gpt-fake-large", tarefa, t["text"], key)
            mini, tm = gerar("gpt-fake-mini", tarefa, t["text"], key)
            res[tarefa].append({"id": t["id"], "text": t["text"], "large": json.loads(large), "mini": json.loads(mini),
                                "t_large": tl, "t_mini": tm})
    for t in amostra[:SUGESTOES]:
        large, tl = gerar("gpt-fake-large", "suggest", t["text"], key)
        mini, tm = gerar("gpt-fake-mini", "suggest", t["text"], key)
        res["suggest"].append({"id": t["id"], "chars_large": len(large), "chars_mini": len(mini), "t_large": tl, "t_mini": tm,
                               "large": large, "mini": mini})
    for dia in DIAS_RELATORIO:
        lote = [t for t in tickets if t["created_at"].startswith(dia)][:150]
        conteudo = "\n".join(f"[{t['id']}] {t['text']}" for t in lote)
        large, tl = gerar("gpt-fake-large", "topics", conteudo, key)
        mini, tm = gerar("gpt-fake-mini", "topics", conteudo, key)
        res["topics"].append({"dia": dia, "tickets": len(lote), "large": json.loads(large)["topics"],
                              "mini": json.loads(mini)["topics"], "t_large": tl, "t_mini": tm})

    if "--json" in sys.argv:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return
    for tarefa in ("classify", "extract"):
        xs = res[tarefa]
        dif = [x for x in xs if x["large"] != x["mini"]]
        print(f"{tarefa}: iguais {len(xs) - len(dif)}/{len(xs)}")
        for x in dif:
            print(f"  {x['id']}: large={x['large']} mini={x['mini']}")
    for x in res["suggest"]:
        print(f"suggest {x['id']}: large {x['chars_large']} caracteres em {x['t_large']} s; mini {x['chars_mini']} em {x['t_mini']} s")
    for x in res["topics"]:
        print(f"topics {x['dia']} ({x['tickets']} tickets): {'iguais' if x['large'] == x['mini'] else 'diferentes'}")


if __name__ == "__main__":
    main()
