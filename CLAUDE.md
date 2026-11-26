# CLAUDE.md

Project context for Claude Code. Read this before writing any code in this repo.

## What this project is

Truth Gate is a grounded question-answering service over a fixed document set. It parses messy documents (PDF, HTML, Markdown), indexes them for hybrid search (dense vectors plus BM25, merged with Reciprocal Rank Fusion), reranks with a cross-encoder, and asks an LLM to answer in strict JSON where every claim cites a retrieved passage. If the evidence is not there, it refuses with an empty citation block.

The single most important rule: the system must never return a claim that is not tied to a passage it actually retrieved. When in doubt, refuse.

Full design docs live in `docs/`. Read the relevant one before starting a milestone:
- `docs/02-architecture.md` for components and repo layout
- `docs/03-data-model-and-contracts.md` for schemas and the API contract
- `docs/04-day2-ingestion-and-hybrid-search.md` for Module 1.1
- `docs/05-day3-generation-and-citations.md` for Module 1.2
- `docs/07-evaluation.md` for the golden set and metrics

## Stack

- Python 3.11+, managed with `uv`
- Parsing: `unstructured` (PDF, HTML, Markdown)
- Database: PostgreSQL with `pgvector` for dense search and ParadeDB `pg_search` for BM25 (Docker image `paradedb/paradedb`). Fallback: Postgres full-text search, or Chroma plus `rank_bm25` if Postgres is not possible
- DB driver: `psycopg` (v3) with `pgvector.psycopg.register_vector`
- Embeddings: OpenAI `text-embedding-3-small` (1536 dims) by default, model name from env
- Reranker: `sentence-transformers` `CrossEncoder`, default `BAAI/bge-reranker-v2-m3`, lighter option `cross-encoder/ms-marco-MiniLM-L-6-v2`
- Generation: `instructor` + `pydantic` v2, OpenAI or Anthropic, model name from env (`LLM_MODEL`)
- API: FastAPI + Uvicorn
- Tests: pytest

Library APIs change between versions. Before using an API from `unstructured`, `instructor` or `pg_search`, check the installed version (`uv pip show <pkg>`) and its docs rather than relying on memory. In particular: Instructor's validation context argument is `context=` in newer versions and `validation_context=` in older ones, and `pg_search` query syntax has changed across releases.

## Commands

```bash
docker compose up -d                       # start Postgres (ParadeDB image)
uv sync                                    # install deps
uv run python scripts/init_db.py           # create extensions, tables, indexes
uv run python scripts/ingest.py data/raw   # parse, chunk, embed, store
uv run python scripts/search.py "query" --strategy parent_child --k 10   # hybrid search with trace
uv run python scripts/compare_chunking.py  # chunking comparison on eval/questions.jsonl
uv run uvicorn truth_gate.api.main:app --reload
uv run python scripts/eval.py              # end-to-end eval against the running API
uv run pytest -q                           # unit tests (no network)
uv run pytest -q -m llm                    # tests that call the LLM
```

## Repo layout

```
src/truth_gate/
  config.py            settings from env (pydantic-settings)
  db.py                connection pool, register_vector
  ingest/              parse.py, chunk.py, embed.py, pipeline.py
  retrieval/           dense.py, sparse.py, fusion.py, rerank.py, retriever.py
  generation/          schemas.py, prompts.py, generator.py, gate.py
  api/                 main.py, routes.py, models.py
scripts/               init_db.py, ingest.py, search.py, compare_chunking.py, eval.py
eval/questions.jsonl   golden question set
tests/                 unit and integration tests
adr/                   architecture decision records
docs/                  build guide
data/raw/              source documents (not committed if private)
```

## Rules for code in this repo

1. Every chunk row stores where it came from: `document_id`, `source_uri`, `page_number` (when the format has pages), `section_path`, and `element_types`. Never write a chunk without these.
2. Passage IDs are deterministic: `{doc_slug}:{strategy_code}:{chunk_index:04d}`. Re-ingesting the same file must give the same IDs.
3. Never merge dense and BM25 results by adding raw scores. Use Reciprocal Rank Fusion on ranks (`k=60` default).
4. Never put full documents into the prompt. The LLM sees at most the top `RERANK_TOP_N` passages (default 5) after reranking.
5. The LLM output model and the API response model are separate Pydantic classes. The LLM output is validated against the retrieved passages before it becomes an API response.
6. Fail closed. If the reranker pre-gate finds nothing relevant, if the model says evidence is insufficient, or if validation still fails after retries, return `status="insufficient_evidence"` with `answer=""`, `claims=[]` and `citations=[]`. Never return a partially validated answer.
7. Log a `reason` code for every refusal: `no_relevant_passages`, `model_reported_insufficient`, or `citation_validation_failed`.
8. Keep `max_retries` for Instructor at 2 or lower. Retries cost money.
9. Secrets only from `.env`. Never hardcode keys or model names.
10. Unit tests must not call external APIs. Mark tests that call the LLM with `@pytest.mark.llm`.

## How to work in this repo

- Work one milestone at a time. Finish the milestone's checkpoint before starting the next.
- After writing a module, run it on real documents from `data/raw` and show the output, not only the tests.
- When you make a design choice that is not in the docs (a chunk size, a threshold, a library swap), say so in your reply so it can go into an ADR.
- Do not add frameworks (LangChain, LlamaIndex) unless asked. The point of this project is to see every step.
