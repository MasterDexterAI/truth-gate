"""Parse, chunk, embed and store documents.

Usage:
  uv run python scripts/ingest.py data/raw/some.pdf --dry-run --show-elements
  uv run python scripts/ingest.py data/raw

Spec: docs/04 Steps 2-4. 
"""

from collections import Counter
from pathlib import Path

import typer
from rich.console import Console
from rich.markup import escape

from truth_gate.config import get_settings
from truth_gate.db import connect
from truth_gate.ingest.parse import iter_files, parse_file
from truth_gate.ingest.pipeline import assign_doc_ids, ingest_file

console = Console()


def main(
    path: Path = typer.Argument(..., exists=True, help="File or directory of documents"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Parse only, write nothing"),
    show_elements: bool = typer.Option(False, "--show-elements", help="Print every element"),
    pdf_strategy: str = typer.Option(None, help='"fast" or "hi_res" (default: PDF_STRATEGY from .env)'),
    force: bool = typer.Option(False, "--force", help="Re-ingest even if the file hash is unchanged"),
) -> None:
    files = iter_files(path)
    if not files:
        console.print(f"[red]No .pdf/.html/.md files under {path}[/red]")
        raise typer.Exit(1)

    if not dry_run:
        _store(files, force)
        return

    for f in files:
        elements = parse_file(f, strategy=pdf_strategy)
        kinds = Counter(e.kind for e in elements)
        console.print(
            f"[bold]{f.name}[/bold]  doc_id={elements[0].doc_id if elements else '-'}  "
            f"elements={len(elements)}  " + "  ".join(f"{k}={v}" for k, v in sorted(kinds.items()))
        )

        if f.suffix.lower() == ".pdf":
            pages = {e.page for e in elements if e.page}
            if elements and pages:
                empty = sorted(set(range(1, max(pages) + 1)) - pages)
                if empty:
                    console.print(f"  [yellow]pages with no text: {empty}[/yellow]")
            if sum(len(e.text) for e in elements) < 200:
                console.print("  [yellow]almost no text: probably scanned, try --pdf-strategy hi_res[/yellow]")
        flattened = [e for e in elements if e.kind == "table" and e.text.startswith("[table: flattened")]
        if flattened:
            console.print(f"  [yellow]{len(flattened)} table(s) came out flattened[/yellow]")

        if show_elements:
            for e in elements:
                preview = " ".join(e.text.split())[:120]
                console.print(
                    f"  {e.kind:<5} p.{e.page if e.page is not None else '-':<3} "
                    f"[cyan]{escape(e.section_path or '-')}[/cyan]\n      {escape(preview)}",
                    highlight=False,
                )


def _store(files: list[Path], force: bool) -> None:
    ids = assign_doc_ids(files)
    totals = Counter()
    with connect(get_settings().database_url) as conn:
        for f in files:
            r = ingest_file(conn, f, ids[f], force=force)
            totals[r.status] += 1
            totals["chunks"] += r.chunks
            totals["embedded"] += r.embedded
            detail = f"chunks={r.chunks} embedded={r.embedded}" if r.status == "ingested" else "unchanged"
            console.print(f"{r.status:<9} {r.document_id:<62} {detail}", highlight=False)
    console.print(
        f"[bold]{totals['ingested']} ingested, {totals['skipped']} skipped, "
        f"{totals['chunks']} chunks written, {totals['embedded']} embedded[/bold]"
    )


if __name__ == "__main__":
    typer.run(main)
