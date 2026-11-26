# Claude Code prompts

Paste one prompt at a time. After each, run the check yourself and read the output before moving on. If Claude Code makes a design choice that is not in the docs, ask it to explain the choice and note it for your ADRs.

## Milestone 0: skeleton (before Tuesday or first 15 minutes)

```
Read CLAUDE.md and docs/02-architecture.md.
Create the project skeleton exactly as in the repo layout: pyproject.toml with uv,
src/truth_gate package, config.py using pydantic-settings reading .env, .env.example
from the architecture doc, docker-compose.yml with the ParadeDB image, and db.py with a
psycopg connection pool that calls pgvector's register_vector on every connection.
Add scripts/init_db.py that runs the schema in docs/03-data-model-and-contracts.md.
Do not write ingestion or retrieval code yet.
Then start the database, run init_db.py and show me the output of \dx and \d chunks.
```

Check: `vector` and `pg_search` extensions exist, `chunks` table has the HNSW and BM25 indexes.

## Milestone 1: parsing (Tuesday)

```
Read docs/04-day2-ingestion-and-hybrid-search.md, step 2.
Implement src/truth_gate/ingest/parse.py: partition a file with unstructured, drop headers,
footers and page numbers, build section_path from Title elements, convert tables to
Markdown from text_as_html, and return a list of Element dataclasses.
Add scripts/ingest.py with --dry-run and --show-elements that prints elements for a file
(kind, page, section_path, first 120 chars).
Run it on the 3 largest files in data/raw and show me the output. Point out any table that
came out flattened and any page that returned no text.
```

Check: read the elements yourself. Tables as rows, sensible section paths.

## Milestone 2: chunking (Tuesday)

```
Read docs/04-day2-ingestion-and-hybrid-search.md step 3 and the passage ID scheme in
docs/03-data-model-and-contracts.md.
Implement src/truth_gate/ingest/chunk.py with three strategies over the same elements:
fixed (400 tokens, no overlap), sliding (400 tokens, 80 overlap) and parent_child
(parents up to ~1200 tokens within a section, children ~200 tokens, never split a table).
Use tiktoken for counting. Every chunk carries all fields listed in the doc and a
deterministic passage ID. Write tests/test_chunking.py covering ID determinism, page
ranges, tables not split, and children pointing to valid parents.
Run the tests, then print chunk counts and average tokens per strategy for data/raw.
```

## Milestone 3: embed and store (Tuesday)

```
Implement src/truth_gate/ingest/embed.py (batched OpenAI embeddings, backoff on rate
limits) and ingest/pipeline.py (hash check per file, delete and re-insert chunks on change,
embed only is_retrievable rows using metadata.embed_text = title + section_path + text).
Wire it into scripts/ingest.py. Run it on data/raw twice and show me that the second run
skips unchanged files. Then run the SQL count-by-strategy query from the Day 2 doc.
```

## Milestone 4: hybrid search with tracing (Tuesday)

```
Read docs/04-day2-ingestion-and-hybrid-search.md steps 5 to 8.
Implement retrieval/dense.py, retrieval/sparse.py (pg_search, using the match function so
punctuation is safe; check the syntax for the installed pg_search version first) and
retrieval/fusion.py (RRF on ranks, k=60, keeping each retriever's rank).
Write tests/test_fusion.py with hand-made lists.
Build scripts/search.py that prints rank, passage_id, dense rank, bm25 rank, rrf score,
source file, page and section, plus a snippet, and --open to print the full parent text.
Run it for 3 questions from eval/questions.jsonl and show me the output.
Also run EXPLAIN on the dense query and confirm the partial HNSW index is used.
```

Check: open the source files at the printed pages and find the text. This is the Day 2 checkpoint.

## Milestone 5: chunking comparison (Tuesday)

```
Read docs/07-evaluation.md.
Build scripts/compare_chunking.py: for each strategy and each mode (dense, bm25, hybrid),
compute hit@5 and MRR@10 over answerable questions in eval/questions.jsonl, matching on
expected_document_id plus must_contain. Print the table and, for each configuration, the
question IDs it missed. Do not tune anything yet, just report.
```

Then decide `CHUNK_STRATEGY` yourself and write down why.

## Milestone 6: reranking (Thursday)

```
Read docs/05-day3-generation-and-citations.md steps 1 and 2.
Add sentence-transformers. Implement retrieval/rerank.py (CrossEncoder, loaded once) and
retrieval/retriever.py (hybrid top 50, rerank, parent expansion and dedupe for
parent_child, return top RERANK_TOP_N as RetrievedPassage objects with all ranks and scores).
Add a script that prints the top rerank score for every question in the eval set, grouped
by answerable and unanswerable, plus the average reranking latency for 50 pairs.
```

Check: choose `RERANK_MIN_SCORE` from the printed distribution.

## Milestone 7: contract and gate (Thursday)

```
Read docs/03-data-model-and-contracts.md (LLM output contract, API models) and
docs/05-day3-generation-and-citations.md steps 3 to 5.
Add instructor, fastapi, uvicorn and anthropic. Implement generation/schemas.py exactly
as specified, generation/prompts.py, generation/generator.py (check the installed
Instructor version for from_provider and the context argument name) and
generation/gate.py with the pre-gate, the three refusal reasons and fail-closed handling.
Write tests/test_contract.py and tests/test_gate.py with no network calls.
Run pytest and show me the results.
```

## Milestone 8: API (Thursday)

```
Implement the FastAPI app in src/truth_gate/api with lifespan loading the pool and
reranker once, and the endpoints /health, /search, /ask, /passages/{passage_id} using the
response models from docs/03-data-model-and-contracts.md. Add request_id and latency_ms.
Start the server and call /ask for one answerable and one near-miss question from the
eval set with debug=true. Show me both responses.
```

Check: the near-miss question returns `insufficient_evidence` with `citations: []`. This is the Day 3 checkpoint.

## Milestone 9: end-to-end eval (Thursday)

```
Build scripts/eval.py as described in docs/07-evaluation.md: call /ask for every question,
save results to eval/results/<timestamp>.jsonl, print the summary with retrieval, gate,
refusal reasons, latency and a list of failures with the top passage and rerank score.
Add tests/test_abstention.py marked llm. Run the eval and show me the summary.
For each failure, tell me which layer you think broke using the debugging order in
docs/08-failure-modes-and-debugging.md, but do not change any code yet.
```

## Sunday helper

```
Read the repo, docs/06-system-design-gym.md and the latest eval results.
List every design decision that is actually implemented (with file and line), the numbers
we have as evidence for each, and the decisions that have no evidence yet.
Do not write the ADRs. I will write them.
```

Write the ADRs yourself. Explaining the decision is the part of the exercise that matters in an interview.
