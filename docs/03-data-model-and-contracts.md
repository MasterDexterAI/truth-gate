# Data model and contracts

## Passage IDs

Every chunk has a deterministic ID:

```
{doc_slug}:{strategy_code}:{chunk_index:04d}
```

- `doc_slug`: lowercase file stem with non-alphanumerics replaced by `-`, for example `leave-policy-2024`
- `strategy_code`: `fx` (fixed size), `sw` (sliding window), `pp` (parent-child parent), `pc` (parent-child child)
- `chunk_index`: position within that document and strategy

Example: `leave-policy-2024:pc:0012`

Same file and same chunking settings give the same IDs, so your eval set, logs and ADRs stay valid after re-ingestion. If two files share a stem, add a short hash of the path to the slug.

## Database schema

Run once in `scripts/init_db.py`. Change `1536` if you use a different embedding model.

```sql
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_search;   -- ParadeDB image; skip on plain Postgres

CREATE TABLE IF NOT EXISTS documents (
  id             TEXT PRIMARY KEY,           -- doc_slug
  source_uri     TEXT NOT NULL,              -- path or URL of the original file
  title          TEXT,
  file_type      TEXT NOT NULL,              -- pdf | html | md
  content_hash   TEXT NOT NULL,              -- sha256 of file bytes
  version        TEXT,                       -- optional, used later
  effective_date DATE,                       -- optional, used later
  ingested_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS chunks (
  id              TEXT PRIMARY KEY,          -- passage ID
  document_id     TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  strategy        TEXT NOT NULL,             -- fixed | sliding | parent_child
  role            TEXT NOT NULL,             -- chunk | parent | child
  parent_id       TEXT REFERENCES chunks(id) ON DELETE CASCADE,
  chunk_index     INT  NOT NULL,
  text            TEXT NOT NULL,
  token_count     INT  NOT NULL,
  page_start      INT,
  page_end        INT,
  section_path    TEXT,                      -- e.g. "Leave policy > Carry forward"
  element_types   TEXT[] NOT NULL,           -- e.g. {NarrativeText,Table}
  is_retrievable  BOOLEAN NOT NULL,          -- false for parent rows
  embedding       vector(1536),              -- NULL when not retrievable
  metadata        JSONB NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS chunks_doc_idx ON chunks (document_id);
CREATE INDEX IF NOT EXISTS chunks_strategy_idx ON chunks (strategy, is_retrievable);

-- Dense index. One partial index per strategy keeps the HNSW graph
-- from being filtered after traversal, which loses recall.
CREATE INDEX IF NOT EXISTS chunks_hnsw_fixed ON chunks
  USING hnsw (embedding vector_cosine_ops) WHERE strategy = 'fixed' AND is_retrievable;
CREATE INDEX IF NOT EXISTS chunks_hnsw_sliding ON chunks
  USING hnsw (embedding vector_cosine_ops) WHERE strategy = 'sliding' AND is_retrievable;
CREATE INDEX IF NOT EXISTS chunks_hnsw_pc ON chunks
  USING hnsw (embedding vector_cosine_ops) WHERE strategy = 'parent_child' AND is_retrievable;

-- BM25 index (ParadeDB pg_search). Check the CREATE INDEX syntax for your installed version.
CREATE INDEX IF NOT EXISTS chunks_bm25 ON chunks
  USING bm25 (id, text, strategy, is_retrievable)
  WITH (key_field = 'id');
```

Fallback if you are on plain Postgres without `pg_search`. This uses Postgres full-text ranking, which is not true BM25, but it is fine for learning the fusion step. Say so in your ADR.

```sql
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS tsv tsvector
  GENERATED ALWAYS AS (to_tsvector('english', text)) STORED;
CREATE INDEX IF NOT EXISTS chunks_tsv_idx ON chunks USING gin (tsv);
```

## Retrieval result model

Used internally and by `/search`. It keeps every rank so you can see why a passage came back.

```python
from pydantic import BaseModel

class RetrievedPassage(BaseModel):
    passage_id: str
    document_id: str
    source_uri: str
    title: str | None
    page_start: int | None
    page_end: int | None
    section_path: str | None
    text: str
    dense_rank: int | None = None      # None if dense search did not return it
    bm25_rank: int | None = None
    rrf_score: float
    rerank_score: float | None = None
    parent_id: str | None = None
```

## LLM output contract

This is what the model must produce. It never reaches the client directly.

```python
from typing import Self
from pydantic import BaseModel, Field, ValidationInfo, model_validator
import re

def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()

class CitedClaim(BaseModel):
    statement: str = Field(
        description="One factual statement answering part of the question, "
                    "ending with its inline labels, e.g. 'Unused leave carries forward up to 10 days [S2].'"
    )
    source_labels: list[str] = Field(
        description="Labels of the passages that support this statement, e.g. ['S2']. Only labels shown in the context."
    )
    quote: str = Field(
        description="A short span copied exactly from the first cited passage that supports the statement."
    )

class LLMAnswer(BaseModel):
    sufficient_evidence: bool = Field(
        description="True only if the passages contain the facts needed to answer. False otherwise."
    )
    claims: list[CitedClaim] = Field(
        default_factory=list,
        description="Empty when sufficient_evidence is false."
    )
    missing_information: str | None = Field(
        default=None,
        description="When sufficient_evidence is false, say what the passages do not contain."
    )

    @model_validator(mode="after")
    def check_against_passages(self, info: ValidationInfo) -> Self:
        passages: dict[str, str] = (info.context or {}).get("passages", {})

        if not self.sufficient_evidence:
            if self.claims:
                raise ValueError("sufficient_evidence is false, so claims must be an empty list.")
            return self

        if not self.claims:
            raise ValueError("sufficient_evidence is true, so at least one claim is required.")

        for i, claim in enumerate(self.claims):
            if not claim.source_labels:
                raise ValueError(f"Claim {i} has no source_labels. Every claim needs at least one.")
            unknown = [l for l in claim.source_labels if l not in passages]
            if unknown:
                raise ValueError(f"Claim {i} cites unknown labels {unknown}. Valid labels: {sorted(passages)}.")
            for l in claim.source_labels:
                if f"[{l}]" not in claim.statement:
                    raise ValueError(f"Claim {i} must include the inline label [{l}] in its statement.")
            if _norm(claim.quote) not in _norm(passages[claim.source_labels[0]]):
                raise ValueError(
                    f"Claim {i} quote was not found in passage {claim.source_labels[0]}. "
                    "Copy the quote exactly from that passage."
                )
        return self
```

The error messages are written for the model, because Instructor sends them back on retry. Clear messages fix more retries.

The quote check is a cheap deterministic test against citation theater. It proves the quoted words exist in the cited passage. It does not prove the passage supports the claim, which is what an entailment check adds later.

## API contract

### `POST /search`

Debug endpoint for retrieval only.

Request:
```json
{ "query": "carry forward limit", "strategy": "parent_child", "k": 10, "rerank": true }
```

Response: `{ "results": [RetrievedPassage, ...], "latency_ms": 143 }`

### `POST /ask`

Request:
```json
{ "question": "How many days of leave can be carried forward?", "debug": false }
```

Answered response:
```json
{
  "request_id": "b3f1c6e2",
  "status": "answered",
  "answer": "Unused earned leave carries forward up to 10 days into the next year [S1]. Anything above 10 days lapses on 31 March [S1].",
  "claims": [
    {
      "statement": "Unused earned leave carries forward up to 10 days into the next year [S1].",
      "citations": ["leave-policy-2024:pp:0003"]
    },
    {
      "statement": "Anything above 10 days lapses on 31 March [S1].",
      "citations": ["leave-policy-2024:pp:0003"]
    }
  ],
  "citations": [
    {
      "label": "S1",
      "passage_id": "leave-policy-2024:pp:0003",
      "document_id": "leave-policy-2024",
      "source_uri": "data/raw/leave-policy-2024.pdf",
      "title": "Leave Policy 2024",
      "page_start": 4,
      "page_end": 4,
      "section_path": "Leave policy > Carry forward",
      "quote": "may be carried forward up to a maximum of 10 days"
    }
  ],
  "refusal_reason": null,
  "latency_ms": 2140
}
```

Refused response:
```json
{
  "request_id": "a91d0c44",
  "status": "insufficient_evidence",
  "answer": "",
  "claims": [],
  "citations": [],
  "refusal_reason": "model_reported_insufficient",
  "missing_information": "The passages describe earned leave but say nothing about paternity leave.",
  "latency_ms": 1820
}
```

`refusal_reason` is one of `no_relevant_passages`, `model_reported_insufficient`, `citation_validation_failed`.

With `"debug": true`, both responses also include `"retrieval": [RetrievedPassage, ...]` with the top 5 and their ranks.

### API response models

```python
from typing import Literal
from pydantic import BaseModel

class Citation(BaseModel):
    label: str
    passage_id: str
    document_id: str
    source_uri: str
    title: str | None
    page_start: int | None
    page_end: int | None
    section_path: str | None
    quote: str | None

class ClaimOut(BaseModel):
    statement: str
    citations: list[str]          # passage IDs

class AskResponse(BaseModel):
    request_id: str
    status: Literal["answered", "insufficient_evidence"]
    answer: str
    claims: list[ClaimOut]
    citations: list[Citation]
    refusal_reason: Literal["no_relevant_passages", "model_reported_insufficient",
                            "citation_validation_failed"] | None = None
    missing_information: str | None = None
    retrieval: list[RetrievedPassage] | None = None
    latency_ms: int
```

Invariant to test: `status == "insufficient_evidence"` implies `answer == ""`, `claims == []` and `citations == []`.
