# Problem statement

## Problem in one sentence

RAG systems answer confidently even when the retrieved documents do not support the answer, and they attach citations that look real but do not back the claim, so nobody can trust them for decisions that carry legal, financial, medical or compliance risk.

## What this means

Most teams do not lack a fluent model or a vector database. What they lack is a boundary between "the documents say this" and "the model filled the gap with something plausible".

A typical RAG pipeline is built to always return an answer. It retrieves some chunks, puts them in the prompt, and the model writes a response. If the right chunk was not retrieved, or the table it needed got flattened during parsing, or the question asks about something the documents never mention, the model still answers. It may even cite a passage, because a citation was requested, and that passage may not say what the answer claims.

So the failure is silent. There is no error, the answer reads well, and the user finds out weeks later that it was wrong.

Truth Gate puts a hard rule in front of the user: every factual claim must point to a specific passage that the system retrieved for this question, and if the system cannot do that, it returns a structured refusal with an empty citation block.

## Where RAG pipelines break

These are the failure points that the Week 1 build targets, in the order the data flows.

1. Parsing. PDFs are page layouts, not data. Naive text extraction interleaves multi-column text and flattens tables without raising an error, so everything downstream works on broken chunks. Module 1.1 uses Unstructured to keep element types (titles, tables, list items) and page numbers.
2. Chunking. Chunks that are too large dilute the match, chunks that are too small lose context. Module 1.1 compares fixed size, sliding window with overlap, and parent-child on your own questions instead of picking one by habit.
3. Retrieval. Dense vectors handle paraphrased questions well but miss exact terms like product codes, clause numbers and error codes. BM25 does the opposite. Module 1.1 runs both and merges them with Reciprocal Rank Fusion.
4. Context. Dumping full documents into a large context window runs into the "lost in the middle" problem (Liu et al., 2023), where models use information at the start and end of a long prompt better than information in the middle. Module 1.2 shortlists 50 candidates and reranks down to 5.
5. Generation. A model asked to cite will produce citations, whether or not they support the claim. Module 1.2 forces strict JSON with Pydantic and Instructor, checks that every cited passage ID was in the retrieved set, and checks that the quoted text exists in that passage.
6. Abstention. Prompting alone does not reliably make a model say "I don't know". Module 1.2 adds a refusal path at three points: before the LLM call (nothing relevant retrieved), from the model itself (it reports insufficient evidence), and after validation (citations fail the checks).

## Evidence this is a real problem

Use these carefully in any public writing. Check the original source and keep its scope.

- Stanford RegLab and HAI evaluated commercial legal research tools that use RAG and reported hallucination rates between 17% and 33% on their benchmark of legal queries (Magesh et al., 2024, "Hallucination-Free? Assessing the Reliability of Leading AI Legal Research Tools"). This is about legal research tools on that benchmark, not all RAG systems.
- Liu et al. (2023), "Lost in the Middle: How Language Models Use Long Contexts", showed performance drops when the relevant information sits in the middle of a long context.
- Anthropic's Contextual Retrieval write-up (September 2024) reported that combining contextual embeddings with contextual BM25 reduced top-20 retrieval failure rate by 49%, and by 67% with reranking added, on their evaluation datasets. This supports hybrid retrieval plus reranking as a direction, measured on their data.

The market research doc in this project lists more figures (market size, pilot failure rates). Several of them come from secondary blogs or vendor benchmarks, so treat them as signals until you trace them to a primary source.

## What Truth Gate is, and what it is not (Week 1 scope)

In scope this week:
- Parsing a messy document set into chunks that keep their source, page and section
- Hybrid search (pgvector dense search plus BM25, merged with RRF)
- Two-stage retrieval (top 50 shortlist, cross-encoder rerank to top 5)
- Strict JSON answers with inline citations that map to passage IDs
- Refusal with an empty citation block when evidence is missing
- A small golden question set to measure retrieval and refusal

Not in scope this week (see `02-architecture.md`, Later section):
- Claim-level entailment checks with an NLI model
- Detecting contradictions between document versions
- Multi-tenant access control (Postgres Row-Level Security)
- Tracing and dashboards
- GraphRAG

Keeping these out is a decision, not an omission. A system that retrieves well and refuses honestly is the base every one of those features depends on.

## Picking your document set

Pick documents where a wrong answer would matter to someone and where you can write questions with known answers. A good set has:

- 20 to 200 documents, in at least 2 of the 3 formats (PDF, HTML, Markdown)
- At least a few tables, because tables are where parsing breaks
- Exact identifiers people search for (policy numbers, clause numbers, product codes, error codes), because that is where dense-only search breaks
- Ideally 2 versions of the same document, so you can see the problem that version metadata solves later

Examples that work well: your company's internal policies and SOPs (only if you are allowed to use them), public regulator circulars and FAQs, a product's documentation plus its changelog, a set of government scheme guidelines, an open-source project's docs and RFCs.

Avoid a set of 3 clean blog posts. It will make every strategy look good and teach you nothing.

## Your PILOT: Problem paragraph

Write one paragraph and save it as `docs/problem.md` in your repo. It should answer:

1. Who asks the questions (a role, not "users")
2. What documents they currently search, and how
3. What goes wrong today, with one concrete example question
4. What it costs when the answer is wrong
5. What "good" looks like for your system, including when it should refuse

Template:

> [Role] needs answers about [topic] from [document set: what, how many, which formats]. Today they [current method], which [what goes wrong]. For example, when asked "[real example question]", [what happens now]. A wrong answer here means [cost]. Truth Gate should answer only from these documents, cite the exact passage for every claim, and refuse when [conditions under which it must say it does not know].

Example:

> Support engineers at a SaaS company need answers about API rate limits, error codes and plan features from 140 pages of product docs (Markdown), 30 release notes (HTML) and 12 PDF contracts. Today they search Confluence and ask in Slack, which gives answers from outdated pages because older docs are never removed. For example, when asked "What is the rate limit on the Pro plan after the March release?", the top search result is the January page with the old limit. A wrong answer here means a customer builds against the wrong limit and opens an escalation. Truth Gate should answer only from these documents, cite the exact passage for every claim, and refuse when the documents do not state the limit for that plan.
