"""Compare chunking strategies x retriever modes on the answerable eval questions.

Usage: uv run python scripts/compare_chunking.py [--questions eval/questions.jsonl]

Spec: docs/04 Step 9, docs/07 Retrieval metrics.
- hit@5: a top-5 passage is from expected_document_id and contains must_contain
- MRR@10: mean of 1 / rank of the first correct passage (0 if not in the top 10)

For parent_child the unit checked is the parent of each retrieved child, because that is what
the system returns (docs/04 Step 3, point 4). Matching ignores case and collapses whitespace.
Writes eval/results/chunking_comparison.md and prints per-question ranks so misses are visible.
"""

import json
import re
from collections import defaultdict
from datetime import date
from pathlib import Path

import typer
from rich.console import Console

from truth_gate.config import get_settings
from truth_gate.db import connect
from truth_gate.retrieval.retriever import hybrid_search

STRATEGIES = ["fixed", "sliding", "parent_child"]
MODES = ["dense", "bm25", "hybrid"]
console = Console(width=170)


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def first_correct_rank(conn, q: dict, strategy: str, mode: str, parents: dict[str, str]) -> int | None:
    results = hybrid_search(conn, q["question"], strategy=strategy, k=10, mode=mode)
    needle = norm(q["must_contain"])
    for rank, p in enumerate(results, 1):
        text = parents.get(p.parent_id, p.text) if p.parent_id else p.text
        if p.document_id == q["expected_document_id"] and needle in norm(text):
            return rank
    return None


def main(questions: Path = typer.Option(Path("eval/questions.jsonl"))) -> None:
    qs = [json.loads(line) for line in questions.read_text().splitlines() if line.strip()]
    answerable = [q for q in qs if q.get("answerable")]
    console.print(f"{len(answerable)} answerable questions (of {len(qs)})\n")

    s = get_settings()
    with connect(s.database_url) as conn:
        parents = {r[0]: r[1] for r in conn.execute("SELECT id, text FROM chunks WHERE role = 'parent'")}
        stats = {
            r[0]: (r[1], r[2])
            for r in conn.execute(
                "SELECT strategy, count(*), avg(token_count)::int FROM chunks WHERE is_retrievable GROUP BY 1"
            )
        }
        ranks: dict[tuple[str, str], dict[str, int | None]] = defaultdict(dict)
        for strategy in STRATEGIES:
            for mode in MODES:
                for q in answerable:
                    ranks[(strategy, mode)][q["id"]] = first_correct_rank(conn, q, strategy, mode, parents)

    rows = []
    for strategy in STRATEGIES:
        for mode in MODES:
            r = ranks[(strategy, mode)].values()
            hit5 = sum(1 for x in r if x and x <= 5) / len(answerable)
            mrr = sum(1 / x for x in r if x and x <= 10) / len(answerable)
            hits = sum(1 for x in r if x and x <= 5)
            rows.append((strategy, mode, hit5, hits, mrr, *stats.get(strategy, (0, 0))))

    lines = [
        f"# Chunking comparison ({date.today()})",
        "",
        f"{len(answerable)} answerable questions from `{questions}`. Embeddings: `{s.embedding_model}`. "
        f"Candidates per retriever: {s.hybrid_top_k}, RRF k={s.rrf_k}. "
        "For parent_child a hit is checked on the parent of the retrieved child.",
        "",
        "| Strategy | Mode | hit@5 | MRR@10 | Retrievable chunks | Avg tokens |",
        "|---|---|---|---|---|---|",
    ]
    for strategy, mode, hit5, hits, mrr, n, avg in rows:
        lines.append(f"| {strategy} | {mode} | {hit5:.2f} ({hits}/{len(answerable)}) | {mrr:.3f} | {n} | {avg} |")

    lines += ["", "## Rank of first correct passage per question (- = not in top 10)", ""]
    header = "| id | type | " + " | ".join(f"{s_[:2]}/{m}" for s_ in STRATEGIES for m in MODES) + " |"
    lines += [header, "|" + "---|" * (2 + len(STRATEGIES) * len(MODES))]
    for q in answerable:
        cells = [str(ranks[(s_, m)][q["id"]] or "-") for s_ in STRATEGIES for m in MODES]
        lines.append(f"| {q['id']} | {q['type']} | " + " | ".join(cells) + " |")

    out = Path("eval/results/chunking_comparison.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n")
    console.print("\n".join(lines), highlight=False)
    console.print(f"\n[bold]Written to {out}[/bold]")


if __name__ == "__main__":
    typer.run(main)
