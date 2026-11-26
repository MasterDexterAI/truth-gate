# Architecture

## Overview

Truth Gate has two paths. The ingestion path runs offline when documents change. The query path runs on every request.

```mermaid
flowchart LR
  subgraph ING["Ingestion path (offline)"]
    A[Raw docs<br/>PDF, HTML, MD] --> B[Parse<br/>Unstructured]
    B --> C[Normalize elements<br/>type, page, section]
    C --> D[Chunk<br/>fixed / sliding / parent-child]
    D --> E[Embed children<br/>and retrievable chunks]
    E --> F[(PostgreSQL<br/>documents + chunks<br/>HNSW + BM25 index)]
  end

  subgraph QRY["Query path (per request)"]
    Q[Question] --> G1[Dense search<br/>pgvector top 50]
    Q --> G2[BM25 search<br/>pg_search top 50]
    G1 --> H[RRF merge<br/>top 50]
    G2 --> H
    H --> I[Cross-encoder rerank<br/>top 5]
    I --> J{Pre-gate<br/>top score above threshold?}
    J -- no --> R[Refusal<br/>empty citations]
    J -- yes --> K[LLM via Instructor<br/>strict JSON contract]
    K --> L{Validate<br/>labels, quotes, sufficiency}
    L -- fails after retries --> R
    L -- model says insufficient --> R
    L -- passes --> M[Answer with inline citations<br/>mapped to passage IDs]
  end

  F -.-> G1
  F -.-> G2
```

## Components

| Component | Responsibility | Module |
|---|---|---|
| `ingest/parse.py` | Turn a file into a list of typed elements with page number and section path | 1.1 |
| `ingest/chunk.py` | Three chunking strategies over the same elements, each producing chunks with deterministic passage IDs | 1.1 |
| `ingest/embed.py` | Batch embeddings with retry, skip rows that already have an embedding for the same content hash | 1.1 |
| `ingest/pipeline.py` | Orchestrate parse, chunk, embed, upsert. Idempotent by `content_hash` | 1.1 |
| `retrieval/dense.py` | pgvector cosine search over retrievable chunks of one strategy | 1.1 |
| `retrieval/sparse.py` | BM25 search over the same chunks | 1.1 |
| `retrieval/fusion.py` | Reciprocal Rank Fusion on ranks, keeps each retriever's rank for tracing | 1.1 |
| `retrieval/rerank.py` | Cross-encoder scoring of (question, passage) pairs | 1.2 |
| `retrieval/retriever.py` | Two-stage retrieval: hybrid top 50, rerank to top 5, parent expansion | 1.2 |
| `generation/schemas.py` | LLM output model with validators | 1.2 |
| `generation/prompts.py` | System prompt and passage formatting with short labels | 1.2 |
| `generation/generator.py` | Instructor call with validation context and bounded retries | 1.2 |
| `generation/gate.py` | Pre-gate, fail-closed handling, mapping labels to passage IDs, refusal reasons | 1.2 |
| `api/` | FastAPI app: `/health`, `/search`, `/ask`, `/passages/{id}` | 1.2 |

## Ingestion path in detail

1. Parse. `unstructured.partition.auto.partition` dispatches by file type. Keep `category` (Title, NarrativeText, ListItem, Table), `metadata.page_number`, and for tables `metadata.text_as_html`.
2. Normalize. Drop headers, footers and page numbers. Build a `section_path` by tracking the most recent Title elements (for example `Leave policy > Carry forward`). Render tables as Markdown or keep the HTML so rows and columns survive.
3. Chunk. Run all three strategies so you can compare them on Tuesday. Store the strategy on each row.
4. Embed. Only rows marked `is_retrievable` get embeddings. Parent chunks in the parent-child strategy are stored without embeddings and fetched by ID.
5. Store. Upsert documents by `content_hash`, delete and re-insert that document's chunks when the hash changes.

## Query path in detail

1. Run dense and BM25 search in parallel, top 50 each, filtered to one chunking strategy.
2. Merge with RRF: `score(d) = sum over retrievers of 1 / (k + rank(d))`, `k = 60`. Keep the top 50.
3. Rerank the 50 with a cross-encoder. Keep the top 5.
4. Parent expansion (parent-child strategy only): replace each child with its parent, dedupe by parent ID, keep order by best child score.
5. Pre-gate: if there are no candidates or the best rerank score is below `RERANK_MIN_SCORE`, refuse without calling the LLM.
6. Label the passages `S1` to `S5` and call the LLM through Instructor with the contract from `03-data-model-and-contracts.md`.
7. Validate: every label exists, every quote appears in its passage, claims are empty if and only if `sufficient_evidence` is false. Instructor retries on validation errors up to 2 times.
8. If validation still fails, refuse. Otherwise map labels to passage IDs and source metadata and return the response.

## Design principles

1. Traceability first. Any chunk you retrieve must lead back to a file, a page and a section, or you cannot debug or cite it.
2. Fusion on ranks, not scores. Cosine similarity and BM25 scores are on different scales.
3. Small, ranked context. 5 reranked passages beat 50 raw ones in the prompt.
4. Contracts at the boundary. The LLM produces data that is validated, not prose that is trusted.
5. Fail closed. A refusal is a correct output. A partially supported answer is a bug.
6. Measure each layer separately. Retrieval hit rate and refusal correctness are different numbers and break for different reasons.

## Configuration

`.env.example`:

```bash
DATABASE_URL=postgresql://truthgate:truthgate@localhost:5432/truthgate
OPENAI_API_KEY=
ANTHROPIC_API_KEY=
EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_DIM=1536
LLM_MODEL=openai/<model-name>          # or anthropic/<model-name>
RERANKER_MODEL=BAAI/bge-reranker-v2-m3
CHUNK_STRATEGY=parent_child            # default strategy for /ask, set after Tuesday's comparison
HYBRID_TOP_K=50
RRF_K=60
RERANK_TOP_N=5
RERANK_MIN_SCORE=0.2                   # placeholder, calibrate on your eval set
LLM_MAX_RETRIES=2
```

## Repo layout

```
truth-gate/
  CLAUDE.md
  README.md
  docker-compose.yml
  pyproject.toml
  .env.example
  data/raw/
  docs/
  adr/
  eval/questions.jsonl
  scripts/
    init_db.py
    ingest.py
    search.py
    compare_chunking.py
    eval.py
  src/truth_gate/
    config.py
    db.py
    ingest/{parse,chunk,embed,pipeline}.py
    retrieval/{dense,sparse,fusion,rerank,retriever}.py
    generation/{schemas,prompts,generator,gate}.py
    api/{main,routes,models}.py
  tests/
    test_chunking.py
    test_fusion.py
    test_contract.py
    test_gate.py
    test_abstention.py          # marked llm
```

## Later (not Week 1)

These come up in the market research and in interviews. They build on the Week 1 system and are listed here so you know where each would plug in.

| Addition | Where it plugs in | What it fixes |
|---|---|---|
| Contextual retrieval (a short document-context line prepended to each chunk before embedding and BM25) | `ingest/chunk.py`, before embedding | Chunks that do not make sense on their own |
| Version metadata (`version`, `effective_date`, `supersedes_id`) and SQL filters | `documents` table, `retrieval/` filters | Old policy versions answering current questions |
| Claim-level entailment (an NLI or hallucination model scoring passage against claim) | `generation/gate.py`, after validation | Quote exists but does not actually support the claim |
| Contradiction detection across retrieved passages | `generation/gate.py` | Two sources disagree and the model picks one silently |
| Postgres Row-Level Security by tenant | `db.py`, schema | One customer's passages leaking into another's answers |
| OpenTelemetry spans per stage | Every module | Knowing which layer failed in production |
| GraphRAG (Neo4j) | A separate retriever behind a router | Multi-hop questions and colliding identifiers across documents |
