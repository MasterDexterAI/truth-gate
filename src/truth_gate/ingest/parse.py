"""Parse a file into typed elements with page number and section path.

Spec: docs/04-day2-ingestion-and-hybrid-search.md, Step 2.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

os.environ.setdefault("UNSTRUCTURED_DISABLE_NOTICE", "1")

from unstructured.partition.auto import partition  # noqa: E402
from unstructured.partition.html import partition_html  # noqa: E402
from unstructured.partition.md import partition_md  # noqa: E402

SUPPORTED_SUFFIXES = {".pdf": "pdf", ".html": "html", ".htm": "html", ".md": "md", ".markdown": "md"}

# Rule 1: page furniture that repeats on every page and carries no content.
DROP_CATEGORIES = {"Header", "Footer", "PageBreak", "PageNumber"}

# Rule 4: HTML boilerplate unstructured does not always drop (it kept <footer> text in testing).
_HTML_BOILERPLATE = re.compile(
    r"<(nav|header|footer|aside|script|style|noscript)\b[^>]*>.*?</\1\s*>", re.IGNORECASE | re.DOTALL
)

# Prefer <article> (sidebars often sit inside <main>), then <main>.
_MAIN_CONTENT = [re.compile(rf"<{t}\b[^>]*>.*</{t}\s*>", re.IGNORECASE | re.DOTALL) for t in ("article", "main")]
# Permalink anchors on headings ("Introduction¶").
_HEADERLINK = re.compile(r"<a\b[^>]*class=\"headerlink\"[^>]*>.*?</a>", re.IGNORECASE | re.DOTALL)

KIND_BY_CATEGORY = {"Title": "title", "ListItem": "list", "Table": "table"}


@dataclass
class Element:
    doc_id: str
    kind: str  # title | text | list | table
    text: str
    page: int | None
    section_path: str  # built from the most recent Title elements
    category: str  # original unstructured category, kept for chunks.element_types


def doc_slug(path: Path) -> str:
    """Lowercase file stem with non-alphanumerics replaced by '-' (docs/03, Passage IDs)."""
    return re.sub(r"[^a-z0-9]+", "-", path.stem.lower()).strip("-")


def file_type(path: Path) -> str:
    try:
        return SUPPORTED_SUFFIXES[path.suffix.lower()]
    except KeyError:
        raise ValueError(f"Unsupported file type: {path.name}") from None


class _TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self.header_rows: set[int] = set()
        self._cell: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            if not self.rows:
                self.rows.append([])
            if tag == "th":
                self.header_rows.add(len(self.rows) - 1)
            self._cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None:
            self.rows[-1].append(" ".join("".join(self._cell).split()))
            self._cell = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def html_table_to_markdown(html: str) -> str:
    """Convert a table's text_as_html to a Markdown table so rows stay rows (rule 3)."""
    p = _TableParser()
    p.feed(html)
    rows = [r for r in p.rows if any(c for c in r)]
    if not rows:
        raise ValueError("table has no rows")
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    esc = lambda c: c.replace("|", "\\|")  # noqa: E731
    lines = ["| " + " | ".join(esc(c) for c in rows[0]) + " |", "|" + " --- |" * width]
    lines += ["| " + " | ".join(esc(c) for c in r) + " |" for r in rows[1:]]
    return "\n".join(lines)


def _table_text(el) -> str:
    html = getattr(el.metadata, "text_as_html", None)
    if html:
        try:
            return html_table_to_markdown(html)
        except Exception:
            return html  # never fall back to the flattened text alone
    # No HTML at all: unstructured flattened the table. Keep it, but flag it so it is visible.
    return f"[table: flattened by parser]\n{el.text}"


CACHE_DIR = Path("data/cache/parse")

# Section headings like "V2 Authentication" or "V2.1 Password Security" (at most two levels,
# so a requirement row such as "2.1.1 Verify that ..." is never mistaken for a heading).
_NUMBERED_HEADING = re.compile(r"^V?(\d{1,2}(?:\.\d{1,2})?)\.?\s+[A-Z][^.]*$")
_TOP_LEVEL_TITLE = re.compile(r"^(Appendix\b|Table of Contents$)", re.IGNORECASE)
_MD_NOISE = re.compile(r"!\[[^\]]*\]\([^)]*\)|\{:[^}]*\}")
_DOT_LEADERS = re.compile(r"(?:\.\s?){12,}")
_LETTERS = re.compile(r"[A-Za-z]")


def _partition(path: Path, ftype: str, strategy: str) -> list:
    if ftype == "html":
        html = path.read_text(encoding="utf-8", errors="replace")
        # Keep only the main content when the page marks it; site menus live outside it.
        for pattern in _MAIN_CONTENT:
            if m := pattern.search(html):
                html = m.group(0)
                break
        html = _HEADERLINK.sub("", html)
        return partition_html(text=_HTML_BOILERPLATE.sub(" ", html))
    if ftype == "pdf":
        return partition(filename=str(path), strategy=strategy, infer_table_structure=True, languages=["eng"])
    # Markdown: drop images and MkDocs attribute lists ("{: style=...}"), which carry no content.
    md = path.read_text(encoding="utf-8", errors="replace")
    md = _MD_NOISE.sub("", md)
    return partition_md(text=md)


def _partition_cached(path: Path, ftype: str, strategy: str) -> list:
    """hi_res takes minutes per PDF, so raw partitions are cached by file hash + strategy."""
    from unstructured.staging.base import elements_from_json, elements_to_json

    digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    cache = CACHE_DIR / f"{doc_slug(path)}.{digest}.{strategy if ftype == 'pdf' else 'default'}.json"
    if cache.exists():
        return elements_from_json(filename=str(cache))
    raw = _partition(path, ftype, strategy)
    cache.parent.mkdir(parents=True, exist_ok=True)
    elements_to_json(raw, filename=str(cache))
    return raw


def parse_file(path: str | Path, strategy: str | None = None) -> list[Element]:
    """Partition a file with unstructured and normalise it into Elements.

    strategy="hi_res" is better for scanned or table-heavy PDFs but needs extra system packages.
    """
    if strategy is None:
        from truth_gate.config import get_settings

        strategy = get_settings().pdf_strategy
    path = Path(path)
    ftype = file_type(path)
    doc_id = doc_slug(path)
    raw =_partition_cached(path, ftype, strategy)
    is_pdf = ftype == "pdf"

    heading_stack: list[tuple[int, str]] = []  # (depth, title)
    last_numbered_depth = -1  # PDFs only: depth of the last numbered heading
    out: list[Element] = []
    for el in raw:
        category = el.category
        if category in DROP_CATEGORIES:
            continue
        text = (el.text or "").strip()
        if category == "Table":
            text = _table_text(el)
        if not text:
            continue
        if _DOT_LEADERS.search(text):
            continue  # table-of-contents lines ("Preface ........ 7") are navigation, not content

        if is_pdf and category != "Table":
            one_line = " ".join(text.split())
            if category != "Title" and _NUMBERED_HEADING.match(one_line) and len(one_line) <= 80:
                category = "Title"  # layout model missed a numbered section heading
            elif category != "Title" and len(_LETTERS.findall(text)) < 3:
                continue  # stray table-cell residue such as "5.1.1.2" or "✓ ✓ ✓"
            elif category == "Title" and len(_LETTERS.findall(text)) < 3:
                category = "UncategorizedText"  # "L1", "#": table header cells, not headings

        if category == "Title":
            title = " ".join(text.split())
            depth = getattr(el.metadata, "category_depth", None)
            if is_pdf:
                # PDF layout models give no usable depth. Derive it from the numbering
                # ("V2" -> 0, "V2.1" -> 1); unnumbered titles nest under the last numbered one.
                m = _NUMBERED_HEADING.match(title)
                if m:
                    depth = m.group(1).count(".")
                    last_numbered_depth = depth
                elif _TOP_LEVEL_TITLE.match(title):
                    depth, last_numbered_depth = 0, -1
                else:
                    depth = last_numbered_depth + 1
            # Rule 2: heading stack. Without category_depth every Title is the same level.
            depth = depth if isinstance(depth, int) else 0
            while heading_stack and heading_stack[-1][0] >= depth:
                heading_stack.pop()
            heading_stack.append((depth, title))

        out.append(
            Element(
                doc_id=doc_id,
                kind=KIND_BY_CATEGORY.get(category, "text"),
                text=text,
                page=getattr(el.metadata, "page_number", None) if ftype == "pdf" else None,
                section_path=" > ".join(t for _, t in heading_stack),
                category=category,
            )
        )
    return out


def iter_files(root: str | Path) -> list[Path]:
    root = Path(root)
    if root.is_file():
        return [root]
    return sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES)
