"""Chunking tests: ID determinism, page ranges, tables not split, valid parents.

Spec: docs/04 Step 3, docs/03 Passage IDs.
"""

import re

import pytest

from truth_gate.ingest.chunk import (
    CHILD_TARGET,
    PARENT_MAX,
    chunk_elements,
    count_tokens,
)
from truth_gate.ingest.parse import Element, doc_slug

STRATEGIES = ["fixed", "sliding", "parent_child"]
ID_RE = re.compile(r"^[a-z0-9-]+:(fx|sw|pp|pc):\d{4}$")


def el(kind, text, page=None, section="Doc > A", category=None):
    cat = category or {"title": "Title", "table": "Table", "list": "ListItem"}.get(kind, "NarrativeText")
    return Element(doc_id="test-doc", kind=kind, text=text, page=page, section_path=section, category=cat)


def sentences(n, word="alpha"):
    return " ".join(f"This is sentence {i} about {word} and its many details." for i in range(n))


def table(rows: int) -> str:
    lines = ["| # | Description | Level |", "| --- | --- | --- |"]
    lines += [f"| 1.{i}.1 | Verify that requirement number {i} is met by the application. | L{i % 3 + 1} |" for i in range(rows)]
    return "\n".join(lines)


@pytest.fixture
def elements():
    return [
        el("title", "A", page=1, section="Doc > A"),
        el("text", sentences(60), page=1, section="Doc > A"),
        el("text", sentences(60, "beta"), page=2, section="Doc > A"),
        el("title", "B", page=3, section="Doc > B"),
        el("table", table(80), page=3, section="Doc > B"),
        el("text", sentences(30, "gamma"), page=4, section="Doc > B"),
        el("title", "C", page=5, section="Doc > C"),
        el("list", "A short list item.", page=5, section="Doc > C"),
    ]


def test_doc_slug():
    from pathlib import Path

    assert doc_slug(Path("data/raw/Leave Policy 2024.pdf")) == "leave-policy-2024"
    assert doc_slug(Path("owasp-asvs-4.0.3.pdf")) == "owasp-asvs-4-0-3"


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_ids_are_deterministic_and_well_formed(elements, strategy):
    first = chunk_elements(elements, strategy)
    second = chunk_elements(elements, strategy)
    assert [c.id for c in first] == [c.id for c in second]
    assert [c.text for c in first] == [c.text for c in second]
    assert len({c.id for c in first}) == len(first), "passage IDs must be unique"
    assert all(ID_RE.match(c.id) for c in first)


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_every_chunk_has_provenance(elements, strategy):
    for c in chunk_elements(elements, strategy):
        assert c.document_id == "test-doc"
        assert c.section_path
        assert c.element_types
        assert c.page_start is not None and c.page_end is not None
        assert c.page_start <= c.page_end
        assert c.token_count == count_tokens(c.text) > 0


def test_page_range_spans_pages():
    els = [el("text", sentences(20), page=3), el("text", sentences(20, "beta"), page=4)]
    chunks = chunk_elements(els, "fixed")
    assert any(c.page_start == 3 and c.page_end == 4 for c in chunks)


def test_fixed_has_no_overlap_and_sliding_overlaps(elements):
    fixed = chunk_elements(elements, "fixed")
    sliding = chunk_elements(elements, "sliding")
    assert all(c.token_count <= 400 + 2 for c in fixed)
    assert len(sliding) > len(fixed)
    # consecutive sliding windows share text at the boundary
    tail = sliding[0].text[-60:]
    assert tail.strip()[:30] in sliding[1].text


def test_parent_child_roles_and_retrievability(elements):
    chunks = chunk_elements(elements, "parent_child")
    parents = {c.id: c for c in chunks if c.role == "parent"}
    children = [c for c in chunks if c.role == "child"]
    assert parents and children
    assert all(not p.is_retrievable and p.parent_id is None for p in parents.values())
    assert all(c.is_retrievable for c in children)
    assert all(":pp:" in pid for pid in parents)
    assert all(":pc:" in c.id for c in children)


def test_children_point_to_valid_parents(elements):
    chunks = chunk_elements(elements, "parent_child")
    parents = {c.id: c for c in chunks if c.role == "parent"}
    for child in (c for c in chunks if c.role == "child"):
        assert child.parent_id in parents
        parent = parents[child.parent_id]
        assert child.section_path == parent.section_path
        # child text comes from its parent (table children repeat the header row)
        for line in child.text.splitlines():
            assert line in parent.text


def test_parents_stay_within_one_section_and_size(elements):
    chunks = chunk_elements(elements, "parent_child")
    for p in (c for c in chunks if c.role == "parent"):
        if "Table" not in p.element_types:
            assert p.token_count <= PARENT_MAX + 5
    by_parent = {}
    for c in (c for c in chunks if c.role == "child"):
        by_parent.setdefault(c.parent_id, set()).add(c.section_path)
    assert all(len(s) == 1 for s in by_parent.values())


def test_table_is_never_split_across_parents(elements):
    tbl = elements[4].text
    parents = [c for c in chunk_elements(elements, "parent_child") if c.role == "parent"]
    holders = [p for p in parents if "| 1.0.1 |" in p.text or "| 1.79.1 |" in p.text]
    assert len(holders) == 1
    assert tbl in holders[0].text


def test_table_children_keep_whole_rows_and_header(elements):
    tbl = elements[4].text
    header = tbl.splitlines()[0]
    rows = set(tbl.splitlines()[2:])
    table_children = [c for c in chunk_elements(elements, "parent_child") if c.role == "child" and header in c.text]
    assert len(table_children) > 1, "80-row table should be split into row groups"
    seen = set()
    for c in table_children:
        assert c.text.splitlines()[0] == header
        body = [line for line in c.text.splitlines()[2:] if line.startswith("| 1.")]
        assert all(line in rows for line in body)  # rows are never cut
        seen.update(body)
    assert seen == rows  # and none are lost


def test_children_are_near_target_size(elements):
    children = [c for c in chunk_elements(elements, "parent_child") if c.role == "child"]
    assert all(c.token_count <= CHILD_TARGET + 40 for c in children)


def test_heading_only_section_merges_into_next():
    els = [
        el("title", "A03:2021 – Injection", section="A03:2021 – Injection"),
        el("title", "Overview", section="A03:2021 – Injection > Overview"),
        el("text", "Injection slides down to the third position.", section="A03:2021 – Injection > Overview"),
    ]
    chunks = chunk_elements(els, "parent_child")
    parents = [c for c in chunks if c.role == "parent"]
    assert len(parents) == 1
    assert parents[0].text.startswith("A03:2021 – Injection")
    assert parents[0].section_path == "A03:2021 – Injection > Overview"
    assert all(c.section_path == parents[0].section_path for c in chunks)
