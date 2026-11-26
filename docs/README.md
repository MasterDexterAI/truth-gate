# Truth Gate build guide

System 1 of AI Engineer HQ cohort 3, Week 1 (retrieval engine).

Truth Gate is a retrieval service that answers questions only from a document set you choose. Every claim in an answer is tied to a source passage ID, and when the documents do not contain the answer, the service returns an empty citation block instead of making one up.

## How to use these files with Claude Code

1. Create an empty repo called `truth-gate`.
2. Put `CLAUDE.md` in the repo root. Claude Code reads it automatically at the start of every session.
3. Put every other file from this guide into `docs/`.
4. Start Claude Code in the repo root and work one milestone at a time using the prompts in `docs/09-claude-code-prompts.md`.
5. Each milestone ends with a checkpoint. Run it yourself and look at the output before you move on. Claude Code writes the boilerplate, but you are the one who has to explain why the pipeline returns what it returns.

## Files in this guide

| File | What it covers | When you need it |
|---|---|---|
| `CLAUDE.md` | Project rules, stack, commands and guardrails for Claude Code | Repo root, always loaded |
| `01-problem-statement.md` | The exact problem Truth Gate solves, scope, and your PILOT: Problem paragraph | Before Tuesday |
| `02-architecture.md` | Components, ingestion path, query path, repo layout, what is out of scope | Before Tuesday, again on Sunday |
| `03-data-model-and-contracts.md` | Database schema, passage ID scheme, Pydantic models, API contract | Tuesday and Thursday |
| `04-day2-ingestion-and-hybrid-search.md` | Module 1.1 build steps | Tuesday (Ship Day 2) |
| `05-day3-generation-and-citations.md` | Module 1.2 build steps | Thursday (Ship Day 3) |
| `06-system-design-gym.md` | Module 1.2.4: retrieval choices, architecture diagram, 3 ADRs | Sunday |
| `07-evaluation.md` | Golden question set, metrics, acceptance criteria | Tuesday onwards |
| `08-failure-modes-and-debugging.md` | What breaks, how to spot it, how to fix it | Whenever something looks wrong |
| `09-claude-code-prompts.md` | Milestone prompts to paste into Claude Code | Every session |

## Week 1 schedule

| Session | Module | What you build | Checkpoint |
|---|---|---|---|
| Ship Day 2 (Tuesday), live build | 1.1 High-performance ingestion and hybrid vector storage | Ingestion pipeline and a hybrid index over a messy document set | Hybrid search returns chunks you can trace back to their source document |
| Ship Day 3 (Thursday), live build | 1.2 Generation, structured contracts and inline citations | FastAPI service returning schema-validated JSON with bracketed source citations | A question whose facts are not in your documents returns an empty citation block |
| Sunday 2 of 6, System Design Gym | 1.2.4 Whiteboarding RAG architectures | Architecture diagram for System 1 and 3 architecture decision records (PILOT: Insight) | You can explain why your system uses its retrieval approach and what would make you change it |

## Before Tuesday

1. Finish setup: Python 3.11+, `uv`, Docker, Claude Code, an OpenAI or Anthropic API key.
2. Pick the document set for your RAG system (guidance in `01-problem-statement.md`).
3. Write your one-paragraph problem statement (PILOT: Problem) and save it as `docs/problem.md` in your repo.

## What to submit

| When | Submit |
|---|---|
| After Tuesday | Repo link, your problem paragraph, the chunking comparison table, and one screenshot of `scripts/search.py` output showing source tracing |
| After Thursday | Repo link, the output of `scripts/eval.py`, and one answered plus one refused `/ask` response as JSON |
| After Sunday | Architecture diagram (Excalidraw export) and the 3 ADRs in `adr/` |

## Where to ask for help

Post in the cohort help channel with 4 things: what you ran, what you expected, what happened, and the trace (`scripts/search.py` output or the `/ask` response with `debug=true`). A question with a trace gets answered faster than "it is not working".
