"""RRF tests with hand-made lists.

Spec: docs/04 Step 7.
"""

import pytest

from truth_gate.retrieval.fusion import rrf


def test_passage_ranked_well_by_both_wins():
    out = rrf({"dense": ["a", "b", "c"], "bm25": ["c", "b", "d"]}, k=60)
    ids = [pid for pid, _, _ in out]
    # b: 1/62 + 1/62 = 0.03226 ; c: 1/63 + 1/61 = 0.03227 ; a: 1/61 ; d: 1/63
    assert ids == ["c", "b", "a", "d"]


def test_scores_and_ranks_are_exact():
    out = {pid: (score, ranks) for pid, score, ranks in rrf({"dense": ["a", "b"], "bm25": ["b"]}, k=60)}
    assert out["b"][0] == pytest.approx(1 / 62 + 1 / 61)
    assert out["b"][1] == {"dense": 2, "bm25": 1}
    assert out["a"][1] == {"dense": 1}  # bm25 did not return it


def test_uses_ranks_not_scores():
    # Same ranks, wildly different raw scores would not matter: only order is passed in.
    first = rrf({"dense": ["x", "y"], "bm25": ["y", "x"]})
    assert first[0][1] == pytest.approx(first[1][1])


def test_top_n_and_empty_lists():
    assert rrf({"dense": [], "bm25": []}) == []
    out = rrf({"dense": [str(i) for i in range(100)]}, top_n=10)
    assert len(out) == 10 and out[0][0] == "0"


def test_smaller_k_weights_top_ranks_more():
    lists = {"dense": ["a", "b"], "bm25": ["b", "c"]}
    assert rrf(lists, k=1)[0][1] / rrf(lists, k=1)[-1][1] > rrf(lists, k=60)[0][1] / rrf(lists, k=60)[-1][1]


def test_duplicate_id_in_one_list_counts_once():
    out = dict((pid, s) for pid, s, _ in rrf({"dense": ["a", "a", "b"]}, k=60))
    assert out["a"] == pytest.approx(1 / 61)
