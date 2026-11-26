# Failure modes and debugging

Grouped by the layer where they start. The symptom often shows up two layers later, which is why tracing each stage matters.

## Parsing

| Symptom | Likely cause | Fix |
|---|---|---|
| Table questions never retrieve the right chunk | Table flattened into a run of words | Use `metadata.text_as_html`, convert to Markdown, keep each table in one chunk |
| Sentences from two columns mixed together | Multi-column PDF read in the wrong order | Try `strategy="hi_res"`, or Docling for that file; compare output |
| A PDF produces almost no text | Scanned PDF with no text layer | `hi_res` with OCR dependencies installed, or exclude and note it in your ADR |
| Same header text in hundreds of chunks | Headers and footers kept | Drop `Header`, `Footer`, `PageNumber` elements |
| HTML chunks full of menu items | Navigation boilerplate kept | Strip `nav`, `footer`, cookie banners before parsing |
| `section_path` empty or wrong | Titles not detected, or depth ignored | Print Title elements for the file; fall back to font-size or Markdown heading levels |

## Chunking

| Symptom | Likely cause | Fix |
|---|---|---|
| Answer split across two chunks, neither retrieved high | Fixed-size cut through the fact | Sliding window or parent-child |
| Top results are near-duplicates | Sliding window overlap | Dedupe by document and page range after RRF, or reduce overlap |
| Correct chunk retrieved but too short to answer | Child chunk without its context | Parent expansion |
| Chunk retrieved for the wrong reason | Chunk too large, covers several topics | Smaller children, split on section boundaries |

## Embedding and storage

| Symptom | Likely cause | Fix |
|---|---|---|
| `expected 1536 dimensions, not 384` | Model and column dimension differ | Match `EMBEDDING_DIM` to the model; recreate the column |
| `can't adapt type 'list'` or similar | `register_vector` not called on the connection | Call it in the pool's configure hook |
| Re-ingest creates duplicate rows | IDs not deterministic, or no hash check | Deterministic passage IDs, skip unchanged `content_hash` |
| Dense search slow, `EXPLAIN` shows sequential scan | Query `WHERE` does not match the partial index | Use the same `strategy` and `is_retrievable` predicates as the index |
| Filtered queries return fewer than k results | HNSW filtered after traversal | Partial index per filter value, raise `hnsw.ef_search`, or exact scan for small sets |

## Hybrid search

| Symptom | Likely cause | Fix |
|---|---|---|
| BM25 query errors on questions with `?`, `:` or quotes | Raw string sent to the query parser | Use the match function, or escape input |
| One retriever always wins | Raw scores added instead of RRF | RRF on ranks |
| Exact codes not found | Dense only, or tokenizer splits the code | Check BM25 returns it alone; adjust the tokenizer if needed |
| Hybrid worse than dense alone | BM25 returning noise for natural-language questions | Check per-type results; consider weighted RRF; this is a finding for ADR-001 |

## Reranking

| Symptom | Likely cause | Fix |
|---|---|---|
| `/ask` takes many seconds on CPU | Large reranker on 50 pairs | Smaller cross-encoder, or rerank top 20 |
| First request very slow | Model loaded per request | Load once in the FastAPI lifespan |
| Threshold refuses everything or nothing | Scores are logits, not probabilities, or threshold not calibrated | Print score distributions on the eval set and pick from data |

## Generation and contract

| Symptom | Likely cause | Fix |
|---|---|---|
| Model answers from general knowledge | Prompt not strict, or no near-miss questions in eval | Rule 1 in the prompt, add near-miss questions, check refusals |
| Frequent `citation_validation_failed` | Quote check too strict | Normalize whitespace, quotes, dashes and case before comparing |
| Citations look right but the passage does not support the claim | Quote exists but proves something else | Expected at this stage; this is what an entailment check adds later. Note examples |
| Model cites `S6` when only 5 passages exist | Label not validated | Unknown-label check in the validator |
| Long answers with one citation at the end | Model wrote prose, not claims | Claim-level schema, inline label required in each statement |
| Cost spikes | Retries on every request | Read the validation errors; fix the prompt or validator; keep `max_retries` at 2 |
| Partial answer returned after validation failure | Exception caught and claims kept | Fail closed: any validation failure returns a refusal |

## Debugging order

When an answer is wrong, check in this order and stop at the first layer that is wrong:

1. `scripts/search.py` with the question: is the right passage in the top 50, and what are its dense and BM25 ranks?
2. `/search` with `rerank: true`: is it in the top 5?
3. `/ask` with `debug: true`: is it in the prompt passages, what did the model return, which validator fired?
4. Open the source file at the cited page and read it yourself.

Write down which layer broke. After a week, the count by layer tells you where to spend time next.
