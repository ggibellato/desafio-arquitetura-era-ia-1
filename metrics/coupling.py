"""Mede o acoplamento de app/helpdesk/ pela Main Sequence (Robert C. Martin).

Uso:
    python metrics/coupling.py <caminho de app/helpdesk> --name <nome>

Grava metrics/results/<nome>.csv (cabeçalho `component,ca,ce,i,a,d`) e
metrics/results/<nome>.png (gráfico A × I com a Main Sequence).

Régua (requisito 3 do enunciado, fixa nas três medições):
- componente: cada módulo .py da pasta medida, incluindo subpastas, exceto
  __init__.py, nomeado pelo caminho com pontos (ex.: adapters.gateway);
- dependência: import, relativo ou absoluto, que resolve para outro componente;
  bibliotecas externas e da biblioteca padrão não contam;
- Ca: quantos componentes importam este; Ce: quantos este importa;
- I = Ce / (Ce + Ca), ou 0 quando os dois são zero;
- A = classes abstratas (herdam de typing.Protocol ou abc.ABC) / classes do
  módulo, ou 0 quando não há classes;
- D = |A + I - 1|, calculado com I e A já arredondados;
- arredondamento para 2 casas, metade para cima (0,125 → 0,13), feito em
  aritmética exata (Fraction) para não depender do float.

O código medido é lido com `ast`, nunca importado nem executado.
"""

from __future__ import annotations

import argparse
import ast
import csv
import math
import sys
from fractions import Fraction
from pathlib import Path

RESULTS = Path(__file__).resolve().parent / "results"
HEADER = ["component", "ca", "ce", "i", "a", "d"]
ABSTRACT_BASES = {"Protocol", "typing.Protocol", "typing_extensions.Protocol", "ABC", "abc.ABC"}


# --------------------------------------------------------------------------- #
# Componentes e dependências                                                   #
# --------------------------------------------------------------------------- #


def discover(root: Path) -> dict[str, Path]:
    """{nome pontuado: arquivo} para cada .py de `root`, sem __init__.py."""
    found = {}
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        if path.name == "__init__.py" or "__pycache__" in rel.parts:
            continue
        found[".".join(rel.with_suffix("").parts)] = path
    return found


def _package_of(component: str) -> list[str]:
    """Pacote onde o módulo mora, relativo à raiz: 'adapters.gateway' → ['adapters']."""
    return component.split(".")[:-1]


def _candidates(node: ast.AST, component: str, root_pkg: str) -> list[list[str]]:
    """Caminhos (relativos à raiz) que um import pode estar nomeando.

    Para `from X import a, b`, cada nome pode ser um submódulo (X.a) ou um
    objeto de X; devolvemos [X, a] e [X, b] e, como reserva, [X].
    """
    if isinstance(node, ast.Import):
        out = []
        for alias in node.names:
            parts = alias.name.split(".")
            if parts[0] == root_pkg:
                out.append(parts[1:])
        return out
    assert isinstance(node, ast.ImportFrom)
    if node.level:
        base = _package_of(component)
        up = node.level - 1
        if up > len(base):
            return []  # sobe acima da raiz medida: fora do escopo
        base = base[: len(base) - up]
    else:
        parts = (node.module or "").split(".")
        if parts[0] != root_pkg:
            return []  # biblioteca externa ou da stdlib
        base = parts[1:]
        return [base + [a.name] for a in node.names] + [base]
    module = node.module.split(".") if node.module else []
    return [base + module + [a.name] for a in node.names] + [base + module]


def dependencies(component: str, tree: ast.AST, components: set[str], root_pkg: str) -> set[str]:
    deps = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        cands = _candidates(node, component, root_pkg)
        if isinstance(node, ast.ImportFrom):
            # `from X import a, b`: cada nome que é um componente conta; se nenhum
            # for, o próprio X conta (o import traz objetos de dentro de X).
            *names, base = cands if cands else [[]]
            hits = {".".join(c) for c in names if ".".join(c) in components}
            if not hits and ".".join(base) in components:
                hits = {".".join(base)}
        else:
            hits = {".".join(c) for c in cands if ".".join(c) in components}
        deps |= hits
    deps.discard(component)
    return deps


# --------------------------------------------------------------------------- #
# Abstração                                                                    #
# --------------------------------------------------------------------------- #


def _base_name(node: ast.expr) -> str:
    if isinstance(node, ast.Subscript):  # Protocol[T]
        node = node.value
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_base_name(node.value)}.{node.attr}"
    return ""


def classes(tree: ast.AST) -> tuple[int, int]:
    """(abstratas, total) entre as classes definidas no módulo."""
    total = abstract = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            total += 1
            if any(_base_name(b) in ABSTRACT_BASES for b in node.bases):
                abstract += 1
    return abstract, total


# --------------------------------------------------------------------------- #
# Métrica                                                                      #
# --------------------------------------------------------------------------- #


def round2(x: Fraction) -> Fraction:
    """Arredonda para 2 casas, metade para cima, em aritmética exata."""
    return Fraction(math.floor(x * 100 + Fraction(1, 2)), 100)


def fmt(x: Fraction) -> str:
    cents = int(x * 100)
    return f"{cents // 100}.{cents % 100:02d}"


def measure(root: Path) -> list[dict]:
    root = root.resolve()
    found = discover(root)
    names = set(found)
    trees = {n: ast.parse(p.read_text(encoding="utf-8"), filename=str(p)) for n, p in found.items()}
    efferent = {n: dependencies(n, trees[n], names, root.name) for n in names}
    afferent = {n: {m for m in names if n in efferent[m]} for n in names}

    rows = []
    for n in sorted(names):
        ca, ce = len(afferent[n]), len(efferent[n])
        i = round2(Fraction(ce, ce + ca)) if ce + ca else Fraction(0)
        abstract, total = classes(trees[n])
        a = round2(Fraction(abstract, total)) if total else Fraction(0)
        d = abs(a + i - 1)  # I e A já arredondados: D sai exato com 2 casas
        rows.append({"component": n, "ca": ca, "ce": ce, "i": i, "a": a, "d": d,
                     "imports": sorted(efferent[n])})
    return rows


# --------------------------------------------------------------------------- #
# Saídas                                                                       #
# --------------------------------------------------------------------------- #


def write_csv(rows: list[dict], path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(HEADER)
        for r in rows:
            w.writerow([r["component"], r["ca"], r["ce"], fmt(r["i"]), fmt(r["a"]), fmt(r["d"])])


def write_chart(rows: list[dict], path: Path, title: str) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(7, 7), dpi=100)
    ax.fill([0, 0.5, 0], [0, 0, 0.5], color="#d62728", alpha=0.12, label="zona de dor (A<0,5, I<0,5, D≥0,5)")
    ax.fill([1, 0.5, 1], [1, 1, 0.5], color="#7f7f7f", alpha=0.12, label="zona de inutilidade")
    ax.plot([0, 1], [1, 0], color="#1f77b4", linewidth=1.5, label="Main Sequence (A + I = 1)")

    by_point: dict[tuple[float, float], list[str]] = {}
    for r in rows:
        by_point.setdefault((float(r["i"]), float(r["a"])), []).append(r["component"])
    for (i, a), names in sorted(by_point.items()):
        ax.scatter([i], [a], s=40 + 20 * len(names), color="#d62728" if i < 0.5 and a < 0.5 and abs(a + i - 1) >= 0.5 else "#2ca02c",
                   zorder=3)
        # Rótulos inclinados: pontos vizinhos no mesmo A não se sobrepõem.
        ax.annotate("\n".join(names), (i, a), textcoords="offset points", xytext=(4, 8), fontsize=8,
                    rotation=45, rotation_mode="anchor", va="bottom")

    ax.set_xlim(-0.05, 1.05)
    ax.set_ylim(-0.05, 1.05)
    ax.set_xlabel("I (instabilidade) = Ce / (Ce + Ca)")
    ax.set_ylabel("A (abstração) = abstratas / classes")
    ax.set_title(f"Main Sequence — {title}")
    ax.set_aspect("equal")
    ax.grid(True, linewidth=0.3)
    ax.legend(loc="upper right", fontsize=8)
    fig.tight_layout()
    fig.savefig(path, metadata={"Software": None})  # sem versão no PNG: arquivo reprodutível
    plt.close(fig)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("path", type=Path, help="pasta app/helpdesk/ de qualquer checkout")
    ap.add_argument("--name", required=True, help="nome do resultado (ex.: v1-coupled)")
    ap.add_argument("--out", type=Path, default=RESULTS, help="pasta de saída (padrão: metrics/results/)")
    args = ap.parse_args(argv)

    if not args.path.is_dir():
        ap.error(f"pasta não encontrada: {args.path}")
    rows = measure(args.path)
    if not rows:
        ap.error(f"nenhum módulo .py em {args.path}")

    args.out.mkdir(parents=True, exist_ok=True)
    csv_path, png_path = args.out / f"{args.name}.csv", args.out / f"{args.name}.png"
    write_csv(rows, csv_path)
    write_chart(rows, png_path, args.name)

    print(f"{'component':<28}{'ca':>4}{'ce':>4}{'i':>7}{'a':>7}{'d':>7}  importa")
    for r in rows:
        print(f"{r['component']:<28}{r['ca']:>4}{r['ce']:>4}{fmt(r['i']):>7}{fmt(r['a']):>7}{fmt(r['d']):>7}  "
              f"{', '.join(r['imports']) or '-'}")
    print(f"\n→ {csv_path}\n→ {png_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
