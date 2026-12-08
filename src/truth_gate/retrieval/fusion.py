"""Reciprocal Rank Fusion on ranks, keeping each retriever's rank.

Spec: docs/04 Step 7. CLAUDE.md rule 3: never add raw dense and BM25 scores.
"""


def rrf(
    result_lists: dict[str, list[str]], k: int = 60, top_n: int = 50
) -> list[tuple[str, float, dict[str, int]]]:
    """result_lists maps retriever name to passage IDs in rank order (best first).

    Returns (passage_id, rrf_score, {retriever: rank}) best first. Ties keep first-seen order.
    """
    scores: dict[str, float] = {}
    ranks: dict[str, dict[str, int]] = {}
    for name, ids in result_lists.items():
        for rank, pid in enumerate(ids, start=1):
            if name in ranks.get(pid, {}):
                continue  # a retriever returning the same ID twice counts once, at its best rank
            scores[pid] = scores.get(pid, 0.0) + 1.0 / (k + rank)
            ranks.setdefault(pid, {})[name] = rank
    ordered = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:top_n]
    return [(pid, score, ranks[pid]) for pid, score in ordered]
