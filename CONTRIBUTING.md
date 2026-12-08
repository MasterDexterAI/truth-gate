# Contributing to Truth Gate

Thanks for working on Truth Gate. This guide covers how to set up the project, how we make changes, and the rules every change must follow.

One rule matters more than the rest: **the system must never return a claim that is not tied to a passage it actually retrieved. When in doubt, refuse.**

## 1. Before you start

Read these first:

- `README.md` for the overview and quickstart
- `docs/README.md` for the build guide, then the doc for the milestone you are working on:
  - `docs/02-architecture.md`: components and repo layout
  - `docs/03-data-model-and-contracts.md`: schemas and the API contract
  - `docs/04-day2-ingestion-and-hybrid-search.md`: Module 1.1
  - `docs/05-day3-generation-and-citations.md`: Module 1.2
  - `docs/07-evaluation.md`: golden set and metrics
  - `docs/08-failure-modes-and-debugging.md`: when something breaks
- `adr/` for decisions already made
- `CLAUDE.md` if you use Claude Code (it holds the same rules as section 5 below)

## 2. Set up your machine

You need:

- Python 3.11+ and [`uv`](https://docs.astral.sh/uv/)
- Docker (for Postgres with pgvector and ParadeDB `pg_search`)
- Git, and the GitHub CLI (`gh`) if you open PRs from the terminal
- An OpenAI and/or Anthropic API key

Then:

```bash
git clone https://github.com/MasterDexterAI/truth-gate.git
cd truth-gate
cp .env.example .env                       # fill in API keys and LLM_MODEL
docker compose up -d                       # Postgres on host port 5433
uv sync                                    # installs runtime + dev deps
uv run python scripts/init_db.py           # extensions, tables, indexes
```

Put source documents in `data/raw/` (PDF, HTML, Markdown). That folder is git-ignored because the documents may be private. Ask the team where to get the shared set.

Then ingest them and run a search to check that everything works:

```bash
uv run python scripts/ingest.py data/raw
uv run python scripts/search.py "your question" --strategy parent_child --k 10
```

## 3. Everyday commands

| Task | Command |
|---|---|
| Start the database | `docker compose up -d` |
| Install / update deps | `uv sync` |
| Create schema | `uv run python scripts/init_db.py` |
| Ingest documents | `uv run python scripts/ingest.py data/raw` |
| Hybrid search with trace | `uv run python scripts/search.py "query" --strategy parent_child --k 10` |
| Compare chunking strategies | `uv run python scripts/compare_chunking.py` |
| Run the API | `uv run uvicorn truth_gate.api.main:app --reload` |
| End-to-end eval (API running) | `uv run python scripts/eval.py` |
| Unit tests (no network) | `uv run pytest -q` |
| Tests that call the LLM | `uv run pytest -q -m llm` |

Add a dependency with `uv add <pkg>` (or `uv add --dev <pkg>` for dev-only tools). Commit both `pyproject.toml` and `uv.lock`.

## 4. How we work

### Branches

- Never commit directly to `main`.
- Branch from an up-to-date `main`:
  ```bash
  git switch main && git pull
  git switch -c <type>/<short-description>
  ```
- Branch types: `feat/`, `fix/`, `docs/`, `test/`, `refactor/`, `chore/`, `eval/`.
  Example: `feat/bm25-sparse-retrieval`.

### One milestone at a time

Work on one milestone at a time. Finish its checkpoint (described in its doc) before you start the next one. Keep PRs small and focused on one change.

### Commits

- Write the subject in the imperative mood, under about 72 characters: `Add RRF fusion over dense and BM25 ranks`.
- Use the body to explain *why*, and note any design choice that is not in the docs.
- Never commit `.env`, API keys, or files from `data/raw/`.

### Before you open a PR

1. `uv run pytest -q` passes.
2. You ran the module on real documents from `data/raw` and you paste the output (search trace, eval numbers, or API response) in the PR description. Tests alone are not enough.
3. If you changed retrieval, chunking, reranking or the prompt, run `scripts/eval.py` and include the before and after numbers, plus the number of questions they are based on.
4. If you made a design choice that is not in the docs (a chunk size, a threshold, a library swap), add or update an ADR (see section 6).
5. Docs and `.env.example` are updated if you added a setting or changed a command.

### Pull requests

Open the PR against `main` with:

- **What** changed and **why**
- **Evidence**: real output and/or eval numbers
- **Design choices** not covered by the docs, with a link to the ADR
- **Risks**: anything that could weaken the refusal path or citation validation

At least one teammate must review before merging. Reviewers should check the rules in section 5 first.

If you use Claude Code v2.1.330 or later, `/ship` can open the PR, review it and fix CI failures for you. Run it from a feature branch, not `main`. It commits **all** uncommitted files, so stash anything that should not go in. You still review and merge the PR yourself.

## 5. Rules for code in this repo

Reviewers will block a PR that breaks any of these.

1. **Provenance on every chunk.** Each chunk row stores `document_id`, `source_uri`, `page_number` (when the format has pages), `section_path` and `element_types`.
2. **Deterministic passage IDs**: `{doc_slug}:{strategy_code}:{chunk_index:04d}`. Re-ingesting the same file must give the same IDs.
3. **No raw score merging.** Merge dense and BM25 results with Reciprocal Rank Fusion on ranks (`RRF_K=60` by default).
4. **No full documents in the prompt.** The LLM sees at most the top `RERANK_TOP_N` passages (default 5) after reranking.
5. **Separate models.** The LLM output model and the API response model are separate Pydantic classes. The LLM output is validated against the retrieved passages before it becomes an API response.
6. **Fail closed.** If the reranker pre-gate finds nothing relevant, if the model says evidence is insufficient, or if validation still fails after retries, return `status="insufficient_evidence"` with `answer=""`, `claims=[]` and `citations=[]`. Never return a partially validated answer.
7. **Log a refusal reason**: `no_relevant_passages`, `model_reported_insufficient` or `citation_validation_failed`.
8. **Instructor `max_retries` ≤ 2.** Retries cost money.
9. **Secrets and model names only from `.env`.** Never hardcode them. Add new settings to `src/truth_gate/config.py` and `.env.example`.
10. **Unit tests never call external APIs.** Mark tests that call an LLM or embedding API with `@pytest.mark.llm`. These are skipped by default.

Also:

- Do not add frameworks such as LangChain or LlamaIndex unless the team agrees. The point of this project is to see every step.
- Library APIs change between versions. Before you use an API from `unstructured`, `instructor` or `pg_search`, check the installed version (`uv pip show <pkg>`) and its docs. For example, Instructor's validation argument is `context=` in newer versions and `validation_context=` in older ones.

## 6. Architecture decision records

Record a decision in `adr/` when it changes behavior and is not already in `docs/`.

- Copy the structure of an existing ADR (`Context`, `Options considered`, `Decision`, `Evidence`, `Consequences`, `What would make us change this`).
- Name it `ADR-NNN-short-title.md` with the next free number.
- Put your own numbers in `Evidence` and say how many questions they come from.
- Start with `Status: proposed`. Change it to `accepted` when the PR merges.

## 7. Tests and evaluation

- Unit tests live in `tests/` and run offline. Put fakes or fixtures in place of the database, embeddings and LLM.
- Every change to the refusal path (`generation/gate.py`) needs a test that proves it still refuses. See `tests/test_abstention.py` and `tests/test_gate.py`.
- Add golden questions to `eval/questions.jsonl` when you find a failure case, including questions that *should* be refused.
- Eval run outputs go in `eval/results/` (git-ignored).

## 8. Getting help

- Check `docs/08-failure-modes-and-debugging.md` first.
- Run `scripts/search.py` with a trace to see what retrieval returned before you blame the LLM.
- Still stuck? Open a GitHub issue or ask in the team channel with the query, the trace and the error.
