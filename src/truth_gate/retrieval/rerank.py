"""Cross-encoder reranker, loaded once.

Spec: docs/05 Step 1. RERANKER_MODEL defaults to cross-encoder/ms-marco-MiniLM-L-6-v2 (local,
free, fast on CPU). That model returns raw logits (roughly -12 to +10), so scores are passed
through a sigmoid to land in 0..1 and RERANK_MIN_SCORE keeps one meaning across models.
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np


class Reranker:
    def __init__(self, model_name: str, max_length: int = 512):
        from sentence_transformers import CrossEncoder

        self.model_name = model_name
        self.model = CrossEncoder(model_name, max_length=max_length, device="cpu")

    def score(self, question: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        logits = np.asarray(self.model.predict([(question, p) for p in passages], batch_size=32), dtype=float)
        if logits.min() < 0 or logits.max() > 1:  # logits, not probabilities
            logits = 1.0 / (1.0 + np.exp(-logits))
        return logits.tolist()


@lru_cache
def get_reranker(model_name: str) -> Reranker:
    return Reranker(model_name)
