"""Hybrid search with source tracing.

Usage:
  uv run python scripts/search.py "query" --strategy parent_child --k 10
  uv run python scripts/search.py "query" --mode bm25 --open 1

Spec: docs/04 Step 8. For each result: dense rank, BM25 rank, RRF score, and file / page / section.
A "-" means that retriever did not return the passage in its top HYBRID_TOP_K.
"""

from pathlib import Path

import typer
from rich.console import Console
from rich.markup import escape

from truth_gate.config import get_settings
from truth_gate.db import connect
from truth_gate.retrieval.retriever import hybrid_search, parent_text

console = Console(width=160)


def _page(p) -> str:
    if p.page_start is None:
        return "-"
    return f"p.{p.page_start}" if p.page_start == p.page_end else f"p.{p.page_start}-{p.page_end}"


def main(
    query: str = typer.Argument(...),
    strategy: str = typer.Option(None, help="fixed | sliding | parent_child (default: CHUNK_STRATEGY)"),
    k: int = typer.Option(10, help="Results to show"),
    mode: str = typer.Option("hybrid", help="hybrid | dense | bm25"),
    open_: int = typer.Option(0, "--open", help="Print the full parent (or chunk) text of result N"),
) -> None:
    s = get_settings()
    strategy = strategy or s.chunk_strategy
    with connect(s.database_url) as conn:
        results = hybrid_search(conn, query, strategy=strategy, k=k, mode=mode)
        console.print(f"[bold]{escape(query)}[/bold]  strategy={strategy} mode={mode} candidates={s.hybrid_top_k}\n")
        console.print(f"{'#':<3}{'passage_id':<52}{'dense':>6}{'bm25':>6}{'rrf':>8}   doc / page / section")
        for i, p in enumerate(results, 1):
            src = Path(p.source_uri).name
            console.print(
                f"{i:<3}{p.passage_id:<52}{p.dense_rank or '-':>6}{p.bm25_rank or '-':>6}{p.rrf_score:>8.4f}   "
                f"{escape(src)}  {_page(p)}  [cyan]{escape(p.section_path or '-')}[/cyan]",
                highlight=False,
            )
            snippet = " ".join(p.text.split())[:150]
            console.print(f"   [dim]\"{escape(snippet)}...\"[/dim]", highlight=False)

        if open_:
            p = results[open_ - 1]
            text = parent_text(conn, p.parent_id) if p.parent_id else p.text
            label = f"parent {p.parent_id}" if p.parent_id else p.passage_id
            console.rule(f"#{open_} {label}  ({Path(p.source_uri).name} {_page(p)})")
            console.print(escape(text or ""), highlight=False)


if __name__ == "__main__":
    typer.run(main)
