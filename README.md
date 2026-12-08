# Truth Gate

Grounded question answering over a fixed document set. Hybrid retrieval (pgvector + BM25, fused with RRF), cross-encoder reranking, and strict JSON answers where every claim cites a retrieved passage. If the evidence is not there, it refuses with an empty citation block.

## Quickstart

```bash
cp .env.example .env                       # fill in API keys and LLM_MODEL
docker compose up -d                       # Postgres with pgvector + pg_search (ParadeDB)
uv sync
uv run python scripts/init_db.py
uv run python scripts/ingest.py data/raw
uv run python scripts/search.py "query" --strategy parent_child --k 10
uv run uvicorn truth_gate.api.main:app --reload
uv run pytest -q
```

## Layout

```
src/truth_gate/   config, db, ingest/, retrieval/, generation/, api/
scripts/          init_db, ingest, search, compare_chunking, eval
eval/             questions.jsonl (golden set), results/
tests/            unit tests (no network); -m llm for LLM tests
adr/              architecture decision records
docs/             build guide, start at docs/README.md
data/raw/         source documents (git-ignored)
```

## Status

| Milestone | Module | State |
|---|---|---|
| Ship Day 2 | 1.1 Ingestion and hybrid search | scaffolded |
| Ship Day 3 | 1.2 Generation and citations | scaffolded |
| Sunday | 1.2.4 Architecture diagram and ADRs | templates in `adr/` |


RAG engine pipeline:

1. parsing
2. chunking
3. retrieval
4. context
5. generation
6. abstention (refusal path)/