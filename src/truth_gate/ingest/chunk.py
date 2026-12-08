"""Three chunking strategies with deterministic passage IDs.

Spec: docs/04 Step 3, docs/03 Passage IDs.

- fixed (fx):         concatenate elements, cut every 400 tokens, no overlap
- sliding (sw):       400-token windows, 80 tokens overlap (stride 320)
- parent_child (pp/pc): parents up to ~1200 tokens within one section, tables never split;
                      children ~200 tokens on element/sentence boundaries, only children retrievable
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

import tiktoken

from truth_gate.ingest.parse import Element

STRATEGY_CODES = {"fixed": "fx", "sliding": "sw"}
PARENT_CODE, CHILD_CODE = "pp", "pc"

FIXED_SIZE = 400
SLIDING_SIZE, SLIDING_OVERLAP = 400, 80
PARENT_MAX = 1200
CHILD_TARGET = 200

ELEMENT_SEP = "\n\n"
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


@lru_cache
def _enc():
    return tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    return len(_enc().encode(text))


@dataclass
class Chunk:
    id: str
    document_id: str
    strategy: str  # fixed | sliding | parent_child
    role: str  # chunk | parent | child
    parent_id: str | None
    chunk_index: int
    text: str
    token_count: int
    page_start: int | None
    page_end: int | None
    section_path: str
    element_types: list[str]
    is_retrievable: bool
    metadata: dict = field(default_factory=dict)


def passage_id(doc_id: str, code: str, index: int) -> str:
    return f"{doc_id}:{code}:{index:04d}"


def _span_fields(els: list[Element]) -> dict:
    pages = [e.page for e in els if e.page is not None]
    return {
        "page_start": min(pages) if pages else None,
        "page_end": max(pages) if pages else None,
        # The section the chunk starts in. A chunk crossing sections keeps the first one.
        "section_path": els[0].section_path if els else "",
        "element_types": list(dict.fromkeys(e.category for e in els)),
    }


# ---------------------------------------------------------------- fixed and sliding


def _token_windows(elements: list[Element], size: int, stride: int) -> list[tuple[str, list[Element]]]:
    """Concatenate element texts, then cut token windows. Tracks which elements each window covers."""
    enc = _enc()
    tokens: list[int] = []
    owner: list[int] = []  # element index for every token
    for i, el in enumerate(elements):
        toks = enc.encode(el.text + ELEMENT_SEP)
        tokens += toks
        owner += [i] * len(toks)

    windows = []
    start = 0
    while start < len(tokens):
        end = min(start + size, len(tokens))
        text = enc.decode(tokens[start:end]).strip()
        covered = sorted(set(owner[start:end]))
        if text:
            windows.append((text, [elements[i] for i in covered]))
        if end == len(tokens):
            break
        start += stride
    return windows


def _window_chunks(elements: list[Element], strategy: str, size: int, stride: int) -> list[Chunk]:
    code = STRATEGY_CODES[strategy]
    out = []
    for i, (text, els) in enumerate(_token_windows(elements, size, stride)):
        out.append(
            Chunk(
                id=passage_id(els[0].doc_id, code, i),
                document_id=els[0].doc_id,
                strategy=strategy,
                role="chunk",
                parent_id=None,
                chunk_index=i,
                text=text,
                token_count=count_tokens(text),
                is_retrievable=True,
                **_span_fields(els),
            )
        )
    return out


def chunk_fixed(elements: list[Element]) -> list[Chunk]:
    return _window_chunks(elements, "fixed", FIXED_SIZE, FIXED_SIZE)


def chunk_sliding(elements: list[Element]) -> list[Chunk]:
    return _window_chunks(elements, "sliding", SLIDING_SIZE, SLIDING_SIZE - SLIDING_OVERLAP)


# ---------------------------------------------------------------- parent-child


@dataclass
class _Piece:
    """A unit of text that is never split further, with the element it came from."""

    text: str
    tokens: int
    element: Element


def _split_text(text: str, max_tokens: int) -> list[str]:
    """Split on sentence boundaries; hard-split a single sentence that is still too long."""
    pieces, current = [], ""
    for sentence in _SENTENCE_END.split(text):
        candidate = f"{current} {sentence}".strip()
        if current and count_tokens(candidate) > max_tokens:
            pieces.append(current)
            current = sentence
        else:
            current = candidate
    if current:
        pieces.append(current)

    enc = _enc()
    out = []
    for p in pieces:
        toks = enc.encode(p)
        if len(toks) <= max_tokens:
            out.append(p)
        else:
            out += [enc.decode(toks[i : i + max_tokens]) for i in range(0, len(toks), max_tokens)]
    return out


def _split_table(md: str, max_tokens: int) -> list[str]:
    """Split a Markdown table into row groups, repeating the header row in each group.

    Rows are never cut, so every child still reads as a table with its column names.
    """
    lines = md.splitlines()
    if len(lines) < 3 or not lines[1].lstrip().startswith("|"):
        return [md]  # not a Markdown table (HTML fallback or flattened): keep whole
    header = lines[:2]
    header_tokens = count_tokens("\n".join(header))
    groups, rows, used = [], [], header_tokens
    for row in lines[2:]:
        t = count_tokens(row) + 1
        if rows and used + t > max_tokens:
            groups.append("\n".join(header + rows))
            rows, used = [], header_tokens
        rows.append(row)
        used += t
    if rows:
        groups.append("\n".join(header + rows))
    return groups


def _group(pieces: list[_Piece], max_tokens: int) -> list[list[_Piece]]:
    groups, current, used = [], [], 0
    sep = count_tokens(ELEMENT_SEP)
    for p in pieces:
        if current and used + sep + p.tokens > max_tokens:
            groups.append(current)
            current, used = [], 0
        current.append(p)
        used += p.tokens + (sep if len(current) > 1 else 0)
    if current:
        groups.append(current)
    return groups


def _make(doc_id, code, idx, strategy, role, parent_id, pieces: list[_Piece], retrievable) -> Chunk:
    text = ELEMENT_SEP.join(p.text for p in pieces)
    els = list(dict.fromkeys(id(p.element) for p in pieces))  # keep order, dedupe
    by_id = {id(p.element): p.element for p in pieces}
    return Chunk(
        id=passage_id(doc_id, code, idx),
        document_id=doc_id,
        strategy=strategy,
        role=role,
        parent_id=parent_id,
        chunk_index=idx,
        text=text,
        token_count=count_tokens(text),
        is_retrievable=retrievable,
        **_span_fields([by_id[i] for i in els]),
    )


def chunk_parent_child(elements: list[Element]) -> list[Chunk]:
    if not elements:
        return []
    doc_id = elements[0].doc_id

    # 1. Sections: consecutive elements with the same section_path. A section that holds only
    #    headings (e.g. "A03:2021 – Injection" directly followed by "Factors") is carried into the
    #    next section, so a bare heading never becomes a 7-token parent that wins a top-5 slot.
    raw_sections: list[list[Element]] = []
    for el in elements:
        if raw_sections and raw_sections[-1][-1].section_path == el.section_path:
            raw_sections[-1].append(el)
        else:
            raw_sections.append([el])
    sections: list[tuple[str, list[Element]]] = []  # (section_path, elements)
    carried: list[Element] = []
    for sec in raw_sections:
        if all(e.kind == "title" for e in sec):
            carried += sec
            continue
        sections.append((sec[-1].section_path, carried + sec))
        carried = []
    if carried:  # trailing headings with no content after them
        sections.append((carried[-1].section_path, carried))

    # 2. Parents: pieces of one section, up to PARENT_MAX tokens. A table is one piece,
    #    so it is never split across parents (an oversized table becomes its own parent).
    parents: list[tuple[str, list[_Piece]]] = []
    for section_path, section in sections:
        pieces: list[_Piece] = []
        for el in section:
            if el.kind == "table":
                pieces.append(_Piece(el.text, count_tokens(el.text), el))
            else:
                pieces += [_Piece(t, count_tokens(t), el) for t in _split_text(el.text, PARENT_MAX)]
        parents += [(section_path, g) for g in _group(pieces, PARENT_MAX)]

    # 3. Children: ~CHILD_TARGET tokens on element/sentence boundaries inside each parent.
    #    Large tables are split by rows with the header repeated (see _split_table).
    out: list[Chunk] = []
    child_idx = 0
    for p_idx, (section_path, parent_pieces) in enumerate(parents):
        parent = _make(doc_id, PARENT_CODE, p_idx, "parent_child", "parent", None, parent_pieces, False)
        parent.section_path = section_path  # the content's section, not a carried heading's
        out.append(parent)
        child_pieces: list[_Piece] = []
        for piece in parent_pieces:
            if piece.tokens <= CHILD_TARGET:
                child_pieces.append(piece)
            elif piece.element.kind == "table":
                child_pieces += [
                    _Piece(t, count_tokens(t), piece.element) for t in _split_table(piece.text, CHILD_TARGET)
                ]
            else:
                child_pieces += [
                    _Piece(t, count_tokens(t), piece.element) for t in _split_text(piece.text, CHILD_TARGET)
                ]
        for group in _group(child_pieces, CHILD_TARGET):
            child = _make(doc_id, CHILD_CODE, child_idx, "parent_child", "child", parent.id, group, True)
            child.section_path = section_path
            out.append(child)
            child_idx += 1
    return out


CHUNKERS = {"fixed": chunk_fixed, "sliding": chunk_sliding, "parent_child": chunk_parent_child}


def chunk_elements(elements: list[Element], strategy: str) -> list[Chunk]:
    return CHUNKERS[strategy](elements)
