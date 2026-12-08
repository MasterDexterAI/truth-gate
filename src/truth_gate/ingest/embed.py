"""Batched local embeddings with sentence-transformers (no API, no cost).

Spec: docs/04 Step 4. The doc assumes OpenAI embeddings with backoff on rate limits; this
project runs a local open-source model instead (EMBEDDING_MODEL, default BAAI/bge-small-en-v1.5),
so there are no rate limits to back off from.
"""

from __future__ import annotations

from functools import lru_cache

from truth_gate.config import get_settings


@lru_cache
def _model(name: str):
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(name, device="cpu")


def _check_dim(vectors, expected: int) -> None:
    if len(vectors) and len(vectors[0]) != expected:
        raise ValueError(
            f"{get_settings().embedding_model} returns {len(vectors[0])}-dim vectors but EMBEDDING_DIM={expected}. "
            "Fix .env and re-run scripts/init_db.py."
        )


def embed_passages(texts: list[str]) -> list[list[float]]:
    """Embed passages (no instruction prefix). Vectors are L2-normalised for cosine search."""
    s = get_settings()
    if not texts:
        return []
    vecs = _model(s.embedding_model).encode(
        texts, batch_size=s.embedding_batch_size, normalize_embeddings=True, show_progress_bar=len(texts) > 200
    )
    _check_dim(vecs, s.embedding_dim)
    return vecs.tolist()


def embed_query(query: str) -> list[float]:
    """Embed a search query. bge models expect EMBEDDING_QUERY_PREFIX on queries only."""
    s = get_settings()
    vec = _model(s.embedding_model).encode([s.embedding_query_prefix + query], normalize_embeddings=True)
    _check_dim(vec, s.embedding_dim)
    return vec[0].tolist()
