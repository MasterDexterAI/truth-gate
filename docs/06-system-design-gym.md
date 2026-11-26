# Sunday: System Design Gym

Module 1.2.4 · Whiteboarding RAG architectures

## Goal

An architecture diagram for System 1 and 3 architecture decision records (PILOT: Insight).

## Checkpoint

You can explain why your system uses its retrieval approach and what would make you change it.

## Before the session

Your System 1 running locally, with Tuesday's chunking comparison and Thursday's eval output at hand. Your ADRs should use your own numbers, not general claims about RAG.

## Choosing a retrieval approach

Choose by the shape of the question and the data, not by what is popular.

| Question or data shape | Approach | Why | What it gets wrong if used alone |
|---|---|---|---|
| Exact attributes: price, plan, date, status, owner, version, tenant | Relational SQL filters on metadata | Deterministic. A price must not depend on similarity | Cannot handle free-text questions |
| Free-text policies, manuals, docs where people paraphrase | Dense vector retrieval | Matches meaning when the words differ | Misses exact identifiers, codes, rare terms |
| Free text plus exact terms (clause numbers, error codes, product names) | Hybrid: dense plus BM25 with RRF, then rerank | Covers both meaning and exact words | Still single-passage; weak on multi-hop |
| Questions that follow relationships across documents ("which policies reference clause 7 and were updated after it changed?"), colliding identifiers ("Article 112" in two different acts) | GraphRAG on a knowledge graph (Neo4j) | Entities and relations are explicit, so multi-hop and disambiguation become graph queries | Expensive to build and keep correct; entity extraction errors become wrong edges |

Most production systems combine these: SQL filters narrow the candidate set (tenant, version, effective date), hybrid retrieval ranks the text, and a graph is added only when the questions need relationships.

### When GraphRAG is worth it

Worth it when:
- A meaningful share of real questions need 2 or more hops across documents
- Entities with the same name mean different things and must be disambiguated
- You need to answer "what is connected to X" questions, not "what does the text say about X"

Not worth it when:
- Most questions are answered by one or two passages
- You cannot keep entity extraction accurate as documents change
- You have not yet measured that hybrid retrieval fails on your questions

For Week 1, the expected answer for most document sets is hybrid retrieval with SQL metadata filters, and a written condition for when you would add a graph.

### When SQL filters must come first

If a question has a hard constraint (a specific version, a tenant, a date range), apply it as a `WHERE` clause before or during retrieval. Do not hope the embedding captures "the 2024 version". Note the pgvector trade-off: filtering after HNSW traversal can drop recall on selective filters, which is why the schema uses partial indexes per strategy, and why large tenants usually get their own partition or index.

## Architecture diagram

Draw it in Excalidraw. Include:

1. The ingestion path: sources, parser, chunker, embedder, Postgres (with both indexes named)
2. The query path: API, dense search, BM25 search, RRF, reranker, pre-gate, LLM with contract, validator, response
3. The 3 refusal exits with their reason codes
4. Numbers on the arrows: top 50, top 5, `k = 60`, your threshold, your measured latency per stage
5. One dotted box for where you would add the next thing (version filters, entailment check, or a graph retriever) and why

A good test: someone who has not seen your code should be able to point at the diagram and say where a wrong citation would be caught.

## ADR template

Save each ADR as `adr/ADR-00N-short-title.md`.

```markdown
# ADR-00N: <decision in a few words>

Status: accepted
Date: YYYY-MM-DD

## Context
What problem forced this decision. Include your document set and the kind of questions it gets.

## Options considered
1. Option A: what it is, what it costs
2. Option B: ...
3. Option C: ...

## Decision
What you chose, in one or two sentences.

## Evidence
Your own numbers: eval results, latency, a failing query from your traces.
Say how many questions the numbers are based on.

## Consequences
What gets easier, what gets harder, what you now have to maintain.

## What would make us change this
Concrete, observable conditions. Example: "If more than 10% of real questions need facts from 2 or more documents that reference each other, evaluate a graph retriever."
```

## The 3 ADRs

### ADR-001: Retrieval approach

Decide between dense only, BM25 only, hybrid with RRF, adding SQL metadata filters, and GraphRAG.

Evidence to include: your hybrid vs dense vs BM25 rows from the chunking comparison, and one query from your traces where hybrid fixed a miss.

### ADR-002: Chunking strategy

Decide between fixed size, sliding window and parent-child, with the sizes you used.

Evidence to include: hit@5 and MRR@10 per strategy, number of chunks, and 2 questions a losing strategy missed with the reason (split table, boundary cut, chunk too broad).

### ADR-003: Citation contract and abstention policy

Decide how the system proves a claim is grounded and when it refuses: label scheme, quote check, pre-gate threshold, retry limit, fail-closed behavior.

Evidence to include: refusal rate on unanswerable questions, false refusal rate on answerable ones, how you set `RERANK_MIN_SCORE`, and how many answers needed a retry.

Optional ADR-004 if you made a real choice there: pgvector vs Chroma, or which reranker and why.

## Interview questions to practise

For each, a good answer uses your own system and numbers.

1. Why hybrid search instead of only vectors? What did BM25 catch that dense missed in your data?
2. Why RRF instead of a weighted sum of scores?
3. Why rerank 50 down to 5 instead of sending 50 to a model with a large context window?
4. How do you know a citation actually supports the claim? What does your quote check prove, and what does it not prove?
5. Your system refused a question a user says is answerable. How do you debug it? Which layer do you check first?
6. When would you add a knowledge graph? What would it cost to keep correct?
7. A policy has a 2022 and a 2024 version. What does your system do today, and what would you change?
8. How would this change for 50 customers with separate documents?

## What to submit

The Excalidraw export of your architecture diagram and the 3 ADRs in `adr/`.
