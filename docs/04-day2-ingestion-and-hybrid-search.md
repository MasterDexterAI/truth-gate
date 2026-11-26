# Ship Day 2: ingestion and hybrid search

Module 1.1 · High-performance ingestion and hybrid vector storage

## Goal

An ingestion pipeline and a hybrid index over a messy document set.

## Checkpoint

Hybrid search returns chunks you can trace back to their source document (file, page, section), ready to connect to the LLM on Thursday.

## Before the session

- Setup finished (Python 3.11+, `uv`, Docker, Claude Code, API key)
- Your document set is in `data/raw/`
- `docs/problem.md` has your PILOT: Problem paragraph
- At least 10 questions written in `eval/questions.jsonl` (format in `07-evaluation.md`). You need them to compare chunking strategies today, and writing them before you see search results keeps you honest.

## How to use Claude Code today

Let Claude Code write the scaffolding: `pyproject.toml`, `docker-compose.yml`, config, DB connection, CLI argument parsing. Spend your attention on parsing output, chunk boundaries and search traces. Prompts for each step are in `09-claude-code-prompts.md`.

## Step 1: project skeleton and database

`docker-compose.yml`:

```yaml
services:
  db:
    image: paradedb/paradedb:latest   # pin a version tag once it works
    environment:
      POSTGRES_USER: truthgate
      POSTGRES_PASSWORD: truthgate
      POSTGRES_DB: truthgate
    ports:
      - "5432:5432"
    volumes:
      - pgdata:/var/lib/postgresql/data
volumes:
  pgdata:
```

The ParadeDB image ships with both `pgvector` and `pg_search`, so dense and BM25 live in one database and you do not have to keep two stores in sync.

Dependencies:

```bash
uv init --package truth-gate
uv add "unstructured[pdf,md,html]" "psycopg[binary,pool]" pgvector openai tiktoken \
       pydantic pydantic-settings python-dotenv rich typer
uv add --dev pytest
```

Run `scripts/init_db.py` with the schema from `03-data-model-and-contracts.md`.

Check: `docker compose exec db psql -U truthgate -c "\dx"` lists `vector` and `pg_search`.

## Step 2: parse

```python
from unstructured.partition.auto import partition

elements = partition(filename=path, strategy="fast")   # try "hi_res" for scanned or table-heavy PDFs
```

For each element keep:
- `element.category` (Title, NarrativeText, ListItem, Table, Header, Footer, PageBreak...)
- `element.text`
- `element.metadata.page_number` (PDF only)
- `element.metadata.text_as_html` for tables

Normalize into your own dataclass:

```python
@dataclass
class Element:
    doc_id: str
    kind: str            # title | text | list | table
    text: str
    page: int | None
    section_path: str    # built from the most recent Title elements
```

Rules:
1. Drop `Header`, `Footer`, `PageBreak` and `PageNumber` elements.
2. Track a heading stack from `Title` elements to build `section_path`. Use `element.metadata.category_depth` if present, otherwise treat every Title as the same level.
3. Convert tables to Markdown from `text_as_html` so rows stay rows. If conversion fails, keep the HTML. Never keep only the flattened `element.text` for a table.
4. For HTML, strip navigation and footer boilerplate before or after parsing. Unstructured removes some of it, but check.

Check before moving on. Print the elements of your 3 messiest files:

```bash
uv run python scripts/ingest.py data/raw/messy.pdf --dry-run --show-elements
```

Look for: tables as rows, multi-column text in the right order, section paths that make sense, no repeated headers on every page. If a PDF returns almost no text, it is scanned and needs `strategy="hi_res"` (requires extra system packages) or OCR. Write down what you found. It goes into your ADR on Sunday.

## Step 3: chunk with 3 strategies

All three run over the same normalized elements. Count tokens with `tiktoken` (`cl100k_base` is fine for counting).

### Fixed size (`fixed`, code `fx`)

Concatenate element texts and cut every 400 tokens. No overlap. Simple baseline, and it will cut sentences and tables in half. That is the point of having it.

### Sliding window (`sliding`, code `sw`)

400-token windows with 80 tokens of overlap (stride 320). The overlap keeps a fact that sits on a boundary inside at least one chunk. Cost: about 25% more chunks and near-duplicate results in search.

### Parent-child (`parent_child`, codes `pp` and `pc`)

1. Build parents by grouping elements under the same section, up to about 1200 tokens. Never split a table across parents.
2. Split each parent into children of about 200 tokens on element or sentence boundaries.
3. Embed and index only the children (`is_retrievable = true`). Store parents with `is_retrievable = false` and no embedding.
4. At query time, retrieve children (precise match) and return the parent (enough context to answer).

### Fields every chunk must have

`id`, `document_id`, `strategy`, `role`, `parent_id`, `chunk_index`, `text`, `token_count`, `page_start`, `page_end`, `section_path`, `element_types`, `is_retrievable`.

A chunk that spans pages 3 to 4 stores `page_start = 3`, `page_end = 4`.

Tip: prefix each chunk with its document title and section path when you embed it (`"Leave Policy 2024 > Carry forward\n\n..."`). Keep the plain chunk in `text` (that is what gets shown, cited and quote-checked) and save the prefixed version in `metadata.embed_text`. This is a light version of contextual retrieval and usually helps short chunks. Record whether you did it, because it changes your comparison.

## Step 4: embed and store

```python
from openai import OpenAI
client = OpenAI()

def embed(texts: list[str], model: str) -> list[list[float]]:
    resp = client.embeddings.create(model=model, input=texts)
    return [d.embedding for d in resp.data]
```

- Batch 100 texts per call.
- Retry with backoff on rate limits.
- Make ingestion idempotent: compute `sha256` of the file; if `documents.content_hash` matches, skip the file; if it changed, delete its chunks and re-insert.
- Register the vector type on every connection: `from pgvector.psycopg import register_vector; register_vector(conn)`.

Check:

```sql
SELECT strategy, role, count(*), avg(token_count)::int, count(embedding) AS embedded
FROM chunks GROUP BY 1, 2 ORDER BY 1, 2;
```

Parents should have 0 embedded rows. Every retrievable row should have an embedding.

## Step 5: dense search

```sql
SELECT id, 1 - (embedding <=> %(qvec)s) AS score
FROM chunks
WHERE strategy = %(strategy)s AND is_retrievable
ORDER BY embedding <=> %(qvec)s
LIMIT %(k)s;
```

The `WHERE` clause matches the partial HNSW index for that strategy, so Postgres can use it. Confirm with `EXPLAIN` that you see an index scan on `chunks_hnsw_*`. For a few thousand rows an exact scan is also fine.

## Step 6: BM25 search

With `pg_search`, using the match function so punctuation in user questions does not break the query parser:

```sql
SELECT id, paradedb.score(id) AS score
FROM chunks
WHERE id @@@ paradedb.match('text', %(query)s)
  AND strategy = %(strategy)s AND is_retrievable
ORDER BY score DESC
LIMIT %(k)s;
```

Check the `pg_search` docs for your installed version. The query functions and operators have changed between releases.

Fallback on plain Postgres:

```sql
SELECT id, ts_rank_cd(tsv, websearch_to_tsquery('english', %(query)s)) AS score
FROM chunks
WHERE tsv @@ websearch_to_tsquery('english', %(query)s)
  AND strategy = %(strategy)s AND is_retrievable
ORDER BY score DESC
LIMIT %(k)s;
```

## Step 7: Reciprocal Rank Fusion

```python
def rrf(result_lists: dict[str, list[str]], k: int = 60, top_n: int = 50):
    """result_lists maps retriever name to passage IDs in rank order (best first)."""
    scores: dict[str, float] = {}
    ranks: dict[str, dict[str, int]] = {}
    for name, ids in result_lists.items():
        for rank, pid in enumerate(ids, start=1):
            scores[pid] = scores.get(pid, 0.0) + 1.0 / (k + rank)
            ranks.setdefault(pid, {})[name] = rank
    ordered = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:top_n]
    return [(pid, score, ranks[pid]) for pid, score in ordered]
```

Why ranks and not scores: cosine similarity sits roughly between 0 and 1, BM25 scores are unbounded and depend on the corpus. Adding them lets one retriever dominate for reasons unrelated to relevance. RRF only cares about position, and a passage that both retrievers rank well rises to the top.

`k = 60` is the value from the original RRF paper (Cormack et al., 2009). A smaller `k` gives more weight to the top few ranks. Keep 60 unless your eval says otherwise.

Write a unit test with 2 hand-made lists where you know the expected order.

## Step 8: search CLI with source tracing

`scripts/search.py` prints, for each result:

```
#  passage_id                     dense  bm25  rrf     doc / page / section
1  leave-policy-2024:pc:0012      3      1     0.0323  leave-policy-2024.pdf  p.4  Leave policy > Carry forward
   "...may be carried forward up to a maximum of 10 days..."
2  hr-faq:pc:0041                 1      -     0.0164  hr-faq.html            -    FAQ > Leave
   "..."
```

A `-` means that retriever did not return the passage in its top 50. This one column tells you whether a result came from meaning, from exact words, or from both.

Add `--open` to print the full parent text for a result, so you can check it against the original file.

## Step 9: compare chunking strategies

Run `scripts/compare_chunking.py`. For each strategy and each retriever mode (dense only, BM25 only, hybrid), compute on your answerable eval questions:

- hit@5: share of questions where a passage from the expected document containing the `must_contain` text is in the top 5
- MRR@10: average of 1 / rank of the first correct passage

Output a table like this and paste your real numbers into your submission:

| Strategy | Mode | hit@5 | MRR@10 | Chunks | Avg tokens |
|---|---|---|---|---|---|
| fixed | dense | | | | |
| fixed | bm25 | | | | |
| fixed | hybrid | | | | |
| sliding | ... | | | | |
| parent_child | ... | | | | |

With 10 to 30 questions, a difference of one or two questions is noise. Look at which questions each strategy misses, not only the totals. Set `CHUNK_STRATEGY` in `.env` to the one you will use on Thursday and write one sentence on why.

## Checkpoint test

You pass Day 2 when all of these are true:

1. `scripts/ingest.py data/raw` runs twice in a row and the second run skips unchanged files.
2. Every retrievable chunk has an embedding, a `document_id`, a `source_uri`, and a `section_path`; PDF chunks have page numbers.
3. `scripts/search.py` shows dense rank, BM25 rank, RRF score and source for each result.
4. For 3 of your eval questions, you open the original file at the printed page and find the text.
5. You can point to one query where BM25 found something dense search missed, and one where the opposite happened.
6. You have the chunking comparison table and a chosen strategy.

## What to submit

Repo link, `docs/problem.md`, the chunking comparison table, and a screenshot of `scripts/search.py` output for one of your questions.
