"""Two-stage retrieval: hybrid top 50, rerank, parent expansion, top RERANK_TOP_N.

Spec: docs/04 Steps 5-8 (stage 1: hybrid search with tracing), docs/05 Step 1 (stage 2: rerank).
"""

from __future__ import annotations

from typing import Literal

from psycopg import Connection
from pydantic import BaseModel

from truth_gate.config import get_settings
from truth_gate.ingest.embed import embed_query
from truth_gate.retrieval.dense import dense_search
from truth_gate.retrieval.fusion import rrf
from truth_gate.retrieval.sparse import bm25_search

Mode = Literal["hybrid", "dense", "bm25"]


class RetrievedPassage(BaseModel):
    """docs/03 Retrieval result model. Keeps every rank so you can see why a passage came back."""

    passage_id: str
    document_id: str
    source_uri: str
    title: str | None
    page_start: int | None
    page_end: int | None
    section_path: str | None
    text: str
    dense_rank: int | None = None  # None if dense search did not return it
    bm25_rank: int | None = None
    rrf_score: float
    rerank_score: float | None = None
    parent_id: str | None = None
    matched_child_id: str | None = None  # parent_child: the child that matched (passage_id is the parent)


PASSAGE_SQL = """
SELECT c.id, c.document_id, d.source_uri, d.title, c.page_start, c.page_end, c.section_path,
       c.text, c.parent_id
FROM chunks c JOIN documents d ON d.id = c.document_id
WHERE c.id = ANY(%s)
"""


def fetch_chunks(conn: Connection, ids: list[str]) -> dict[str, tuple]:
    return {r[0]: r for r in conn.execute(PASSAGE_SQL, (ids,))}


def hybrid_search(
    conn: Connection,
    query: str,
    strategy: str | None = None,
    k: int | None = None,
    mode: Mode = "hybrid",
    candidates: int | None = None,
) -> list[RetrievedPassage]:
    """Stage 1. Dense and BM25 each return `candidates` (HYBRID_TOP_K) IDs; RRF merges ranks.

    mode="dense" or "bm25" runs one retriever alone (still reported through RRF so the output
    shape is identical), which compare_chunking.py uses to compare retriever modes.
    """
    s = get_settings()
    strategy = strategy or s.chunk_strategy
    candidates = candidates or s.hybrid_top_k
    k = k or candidates

    lists: dict[str, list[str]] = {}
    if mode in ("hybrid", "dense"):
        lists["dense"] = [pid for pid, _ in dense_search(conn, embed_query(query), strategy, candidates)]
    if mode in ("hybrid", "bm25"):
        lists["bm25"] = [pid for pid, _ in bm25_search(conn, query, strategy, candidates)]

    fused = rrf(lists, k=s.rrf_k, top_n=k)
    rows = fetch_chunks(conn, [pid for pid, _, _ in fused])
    out = []
    for pid, score, ranks in fused:
        r = rows[pid]
        out.append(
            RetrievedPassage(
                passage_id=pid,
                document_id=r[1],
                source_uri=r[2],
                title=r[3],
                page_start=r[4],
                page_end=r[5],
                section_path=r[6],
                text=r[7],
                parent_id=r[8],
                dense_rank=ranks.get("dense"),
                bm25_rank=ranks.get("bm25"),
                rrf_score=score,
            )
        )
    return out


def parent_text(conn: Connection, parent_id: str) -> str | None:
    row = conn.execute("SELECT text FROM chunks WHERE id = %s", (parent_id,)).fetchone()
    return row[0] if row else None


RerankOn = Literal["child", "parent"]


def retrieve(
    conn: Connection,
    question: str,
    reranker=None,
    strategy: str | None = None,
    top_n: int | None = None,
    rerank_on: RerankOn = "child",
) -> list[RetrievedPassage]:
    """Stage 1 hybrid + stage 2 cross-encoder. Returns at most RERANK_TOP_N passages, best first.

    Candidate pool: every passage either retriever returned (up to 2 x HYBRID_TOP_K), not only
    the fused top 50, so a passage ranked #1 by just one retriever is always reranked.

    parent_child: children are what matched; they are expanded to their parent, deduplicated by
    parent ID (keeping the best child's ranks and score), and the parent text is what is returned
    and later shown to the LLM and quote-checked. passage_id is then the parent's ID and
    matched_child_id records which child matched. rerank_on="parent" scores parent text instead.
    """
    from truth_gate.retrieval.rerank import get_reranker

    s = get_settings()
    strategy = strategy or s.chunk_strategy
    top_n = top_n or s.rerank_top_n
    reranker = reranker or get_reranker(s.reranker_model)

    candidates = hybrid_search(conn, question, strategy=strategy, k=2 * s.hybrid_top_k)
    if not candidates:
        return []

    if strategy != "parent_child":
        for p, score in zip(candidates, reranker.score(question, [p.text for p in candidates])):
            p.rerank_score = score
        candidates.sort(key=lambda p: p.rerank_score, reverse=True)
        return candidates[:top_n]

    parents = {r[0]: r for r in fetch_chunks(conn, list({p.parent_id for p in candidates if p.parent_id})).values()}

    def as_parent(child: RetrievedPassage) -> RetrievedPassage:
        r = parents[child.parent_id]
        return child.model_copy(
            update={
                "passage_id": r[0],
                "text": r[7],
                "page_start": r[4],
                "page_end": r[5],
                "section_path": r[6],
                "parent_id": None,
                "matched_child_id": child.passage_id,
            }
        )

    if rerank_on == "child":
        for p, score in zip(candidates, reranker.score(question, [p.text for p in candidates])):
            p.rerank_score = score
        candidates.sort(key=lambda p: p.rerank_score, reverse=True)
        best: dict[str, RetrievedPassage] = {}
        for child in candidates:  # best-scoring child first, so the first per parent wins
            if child.parent_id not in best:
                best[child.parent_id] = as_parent(child)
        return list(best.values())[:top_n]

    # rerank_on == "parent": dedupe by parent keeping the best-fused child, then score parent text
    best = {}
    for child in candidates:  # already in RRF order
        if child.parent_id not in best:
            best[child.parent_id] = as_parent(child)
    expanded = list(best.values())
    for p, score in zip(expanded, reranker.score(question, [p.text for p in expanded])):
        p.rerank_score = score
    expanded.sort(key=lambda p: p.rerank_score, reverse=True)
    return expanded[:top_n]
