"""Parse, chunk, embed, upsert. Idempotent by content_hash.

Spec: docs/04 Step 4.
- sha256 of the file bytes; unchanged file -> skip; changed file -> delete its rows and re-insert.
- Only is_retrievable rows are embedded, using metadata.embed_text = title > section_path + text.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from psycopg import Connection
from psycopg.types.json import Jsonb

from truth_gate.ingest.chunk import CHUNKERS, Chunk
from truth_gate.ingest.embed import embed_passages
from truth_gate.ingest.parse import Element, doc_slug, file_type, parse_file


@dataclass
class IngestResult:
    path: Path
    document_id: str
    status: str  # skipped | ingested
    chunks: int = 0
    embedded: int = 0


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def assign_doc_ids(files: list[Path]) -> dict[Path, str]:
    """doc_slug per file; when two files share a slug, add a short hash of the path (docs/03)."""
    slugs: dict[str, list[Path]] = {}
    for f in files:
        slugs.setdefault(doc_slug(f), []).append(f)
    out = {}
    for slug, paths in slugs.items():
        for f in paths:
            out[f] = slug if len(paths) == 1 else f"{slug}-{hashlib.sha1(str(f).encode()).hexdigest()[:6]}"
    return out


_NOT_A_TITLE = {"table of contents", "contents", "frontispiece"}


def document_title(elements: list[Element], path: Path) -> str:
    """First real heading. PDFs often open with a cover page or a contents list, so for PDFs
    prefer the first line of the cover text when it reads like a title."""
    if file_type(path) == "pdf":
        cover = []
        for e in elements:
            if e.kind == "title" or e.page != 1:
                break
            cover.append(e.text)
        line = " ".join(" ".join(cover).replace("()", " ").split())
        if 3 <= len(line) <= 120:
            return line
    for e in elements:
        if e.kind == "title" and " ".join(e.text.split()).lower() not in _NOT_A_TITLE:
            return " ".join(e.text.split())
    return path.stem


def embed_text(title: str, chunk: Chunk) -> str:
    """Contextual prefix for the embedding only; chunk.text stays plain for display and quote checks."""
    path = chunk.section_path or ""
    if not path:
        prefix = title
    elif path.startswith(title):
        prefix = path
    else:
        prefix = f"{title} > {path}"
    return f"{prefix}\n\n{chunk.text}"


def build_chunks(elements: list[Element], title: str, source_uri: str) -> list[Chunk]:
    chunks: list[Chunk] = []
    for chunker in CHUNKERS.values():
        chunks += chunker(elements)
    for c in chunks:
        if not c.section_path:
            c.section_path = title  # front matter before the first heading (e.g. a PDF cover page)
        c.metadata["source_uri"] = source_uri  # CLAUDE.md rule 1: provenance on every chunk row
        if c.is_retrievable:
            c.metadata["embed_text"] = embed_text(title, c)
    return chunks


INSERT_CHUNK = """
INSERT INTO chunks (id, document_id, strategy, role, parent_id, chunk_index, text, token_count,
                    page_start, page_end, section_path, element_types, is_retrievable, embedding, metadata)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
"""


def ingest_file(conn: Connection, path: Path, doc_id: str, force: bool = False) -> IngestResult:
    digest = file_hash(path)
    source_uri = str(path)
    row = conn.execute("SELECT content_hash FROM documents WHERE id = %s", (doc_id,)).fetchone()
    if row and row[0] == digest and not force:
        return IngestResult(path, doc_id, "skipped")

    elements = parse_file(path)
    for e in elements:
        e.doc_id = doc_id
    title = document_title(elements, path)
    chunks = build_chunks(elements, title, source_uri)

    retrievable = [c for c in chunks if c.is_retrievable]
    vectors = embed_passages([c.metadata["embed_text"] for c in retrievable])
    vec_by_id = {c.id: v for c, v in zip(retrievable, vectors)}

    with conn.transaction():
        conn.execute("DELETE FROM documents WHERE id = %s", (doc_id,))  # cascades to chunks
        conn.execute(
            "INSERT INTO documents (id, source_uri, title, file_type, content_hash) VALUES (%s, %s, %s, %s, %s)",
            (doc_id, source_uri, title, file_type(path), digest),
        )
        with conn.cursor() as cur:
            # Parents come before their children in the list, so the parent_id FK is satisfied.
            cur.executemany(
                INSERT_CHUNK,
                [
                    (
                        c.id, c.document_id, c.strategy, c.role, c.parent_id, c.chunk_index, c.text,
                        c.token_count, c.page_start, c.page_end, c.section_path, c.element_types,
                        c.is_retrievable,
                        np.array(vec_by_id[c.id], dtype=np.float32) if c.id in vec_by_id else None,
                        Jsonb(c.metadata),
                    )
                    for c in chunks
                ],
            )
    return IngestResult(path, doc_id, "ingested", chunks=len(chunks), embedded=len(vec_by_id))
