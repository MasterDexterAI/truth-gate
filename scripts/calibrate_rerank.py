"""Print the top rerank score for every eval question, to choose RERANK_MIN_SCORE.

Usage: uv run python scripts/calibrate_rerank.py [--rerank-on child|parent|both]

Spec: docs/05 Steps 1-2, docs/09 Milestone 6. Also reports, for answerable questions, whether a
correct passage (expected document + must_contain) is in the final top RERANK_TOP_N, and the
average latency of scoring 50 (question, passage) pairs.
"""

import json
import re
import statistics
import time
from pathlib import Path

import typer
from rich.console import Console

from truth_gate.config import get_settings
from truth_gate.db import connect
from truth_gate.retrieval.rerank import get_reranker
from truth_gate.retrieval.retriever import hybrid_search, retrieve

console = Console(width=170)


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def correct_rank(q, passages) -> int | None:
    for i, p in enumerate(passages, 1):
        if p.document_id == q["expected_document_id"] and norm(q["must_contain"]) in norm(p.text):
            return i
    return None


def main(
    questions: Path = typer.Option(Path("eval/questions.jsonl")),
    rerank_on: str = typer.Option("both", help="child | parent | both"),
) -> None:
    s = get_settings()
    qs = [json.loads(line) for line in questions.read_text().splitlines() if line.strip()]
    reranker = get_reranker(s.reranker_model)
    modes = ["child", "parent"] if rerank_on == "both" else [rerank_on]

    with connect(s.database_url) as conn:
        # latency for 50 pairs (warm model)
        pool = [p.text for p in hybrid_search(conn, qs[0]["question"], k=50)]
        reranker.score(qs[0]["question"], pool[:5])
        timings = []
        for _ in range(3):
            t = time.perf_counter()
            reranker.score(qs[0]["question"], pool[:50])
            timings.append((time.perf_counter() - t) * 1000)
        console.print(f"Reranker {s.reranker_model}: {statistics.mean(timings):.0f} ms per 50 pairs (mean of 3)\n")

        for mode in modes:
            console.rule(f"rerank_on={mode}  strategy={s.chunk_strategy}  top_n={s.rerank_top_n}")
            rows = []
            for q in qs:
                t = time.perf_counter()
                ps = retrieve(conn, q["question"], reranker=reranker, rerank_on=mode)
                ms = (time.perf_counter() - t) * 1000
                top = ps[0].rerank_score if ps else 0.0
                rank = correct_rank(q, ps) if q.get("answerable") else None
                rows.append((q, top, rank, ms, ps[0] if ps else None))

            for group, flag in (("ANSWERABLE", True), ("UNANSWERABLE", False)):
                console.print(f"\n[bold]{group}[/bold]")
                for q, top, rank, ms, p0 in sorted((r for r in rows if bool(r[0].get("answerable")) == flag), key=lambda r: -r[1]):
                    hit = "" if not flag else (f"correct@{rank}" if rank else "[red]correct passage not in top 5[/red]")
                    console.print(
                        f"  {q['id']} {q['type']:<14} top={top:.4f}  {hit:<28} {p0.passage_id if p0 else '-':<52} "
                        f"[dim]{q['question'][:60]}[/dim]",
                        highlight=False,
                    )
            ans = [r[1] for r in rows if r[0].get("answerable")]
            una = [r[1] for r in rows if not r[0].get("answerable")]
            found = sum(1 for r in rows if r[0].get("answerable") and r[2])
            console.print(
                f"\nanswerable top score: min {min(ans):.4f}  median {statistics.median(ans):.4f}\n"
                f"unanswerable top score: max {max(una):.4f}  median {statistics.median(una):.4f}\n"
                f"correct passage in top {s.rerank_top_n}: {found}/{len(ans)}   "
                f"retrieve() latency p50 {statistics.median(r[3] for r in rows):.0f} ms\n"
            )


if __name__ == "__main__":
    typer.run(main)
