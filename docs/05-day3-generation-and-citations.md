# Ship Day 3: generation, structured contracts and inline citations

Module 1.2 · Generation, structured contracts and inline citations

## Goal

A FastAPI retrieval service that returns schema-validated JSON with bracketed source citations.

## Checkpoint

Given a question whose facts are not in your documents, the system returns an empty citation block instead of a made-up answer.

## Before the session

- Tuesday's ingestion pipeline working and `CHUNK_STRATEGY` chosen
- `eval/questions.jsonl` has at least 20 questions, including at least 5 unanswerable ones (see `07-evaluation.md`)

## Common failure to avoid

Dumping full documents into the prompt because the context window is large. Models use information in the middle of a long context worse than information at the start or end ("lost in the middle", Liu et al., 2023), you pay for every token, and citations become vague because the model cannot point to a small passage. Today you send 5 reranked passages and nothing else.

## Step 1: two-stage retrieval

Stage 1 is Tuesday's hybrid search with `HYBRID_TOP_K = 50`. Stage 2 is a cross-encoder.

```python
from sentence_transformers import CrossEncoder

class Reranker:
    def __init__(self, model_name: str):
        self.model = CrossEncoder(model_name, max_length=512)

    def score(self, question: str, passages: list[str]) -> list[float]:
        return self.model.predict([(question, p) for p in passages]).tolist()
```

Why two stages: a bi-encoder (your embedding model) encodes the question and each passage separately, which is fast enough to search thousands of chunks but loses detail. A cross-encoder reads the question and passage together, which is more accurate but too slow to run on the whole corpus. So the cheap stage finds 50 candidates and the accurate stage picks 5.

Notes:
- Load the reranker once at app startup (FastAPI lifespan), not per request.
- `bge-reranker-v2-m3` is multilingual and stronger; `ms-marco-MiniLM-L-6-v2` is much faster on CPU. Measure latency for 50 pairs on your machine and record it.
- Check whether your model returns logits or 0 to 1 scores, because your threshold depends on it.

For the parent-child strategy, rerank the children (they are what matched), then expand to parents, dedupe by parent ID, and keep the top `RERANK_TOP_N` parents. Alternatively, rerank the parents directly. Try both on 5 questions and keep the one that ranks correct passages higher.

## Step 2: pre-gate

Before calling the LLM:

```python
if not passages or passages[0].rerank_score < settings.rerank_min_score:
    return refusal(reason="no_relevant_passages")
```

This saves an LLM call on questions that have nothing to do with your documents. It does not handle near-miss questions (same topic, missing fact). The model and the validators handle those.

Calibrate `RERANK_MIN_SCORE` with your eval set: print the top rerank score for every answerable and unanswerable question and pick a value that refuses clearly unrelated questions without refusing answerable ones. Start conservative (low). A threshold that is too high makes the system refuse everything, which passes the checkpoint and fails the user.

## Step 3: prompt

Label passages `S1` to `S5` in rerank order. Short labels are easier for the model to copy exactly than long passage IDs; your code maps them back.

```python
SYSTEM_PROMPT = """You answer questions using only the passages provided.

Rules:
1. Use only facts stated in the passages. Do not use outside knowledge, even if you are confident.
2. Split your answer into claims. Each claim is one factual statement.
3. Every claim ends with the labels of the passages that support it, like [S2] or [S1][S3].
4. For each claim, copy a short exact quote from the first cited passage that supports it.
5. If the passages do not contain the facts needed to answer, set sufficient_evidence to false,
   return no claims, and say what information is missing.
6. Answering part of the question is allowed only if that part is fully supported.
   Do not fill gaps with assumptions.
"""

def format_passages(passages) -> tuple[str, dict[str, str]]:
    blocks, label_map = [], {}
    for i, p in enumerate(passages, start=1):
        label = f"S{i}"
        label_map[label] = p.text
        header = f"[{label}] {p.title or p.document_id}"
        if p.section_path:
            header += f" | {p.section_path}"
        if p.page_start:
            header += f" | page {p.page_start}"
        blocks.append(f"{header}\n{p.text}")
    return "\n\n---\n\n".join(blocks), label_map
```

User message:

```
Passages:
{formatted_passages}

Question: {question}
```

## Step 4: structured output with Instructor

Use the `LLMAnswer` model from `03-data-model-and-contracts.md`.

```python
import instructor

client = instructor.from_provider(settings.llm_model)   # "openai/<model>" or "anthropic/<model>"

def generate(question: str, passages) -> LLMAnswer:
    context_text, label_map = format_passages(passages)
    return client.chat.completions.create(
        response_model=LLMAnswer,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Passages:\n{context_text}\n\nQuestion: {question}"},
        ],
        context={"passages": label_map},   # older Instructor versions: validation_context=
        max_retries=settings.llm_max_retries,
        max_tokens=1024,                   # required for Anthropic
        temperature=0,
    )
```

What happens on a validation error: Instructor sends the error message back to the model and asks again, up to `max_retries`. If it still fails, it raises an exception. That is why the validator messages in the contract are written as instructions.

Check the Instructor docs for your installed version if `from_provider` or `context=` is not available. `instructor.from_openai(OpenAI())` and `instructor.from_anthropic(Anthropic())` are the older entry points.

## Step 5: the gate

`generation/gate.py` turns everything into one of two outcomes.

```python
def answer_question(question: str) -> AskResponse:
    passages = retriever.retrieve(question)                  # top 5 after rerank and expansion
    if not passages or passages[0].rerank_score < settings.rerank_min_score:
        return refusal("no_relevant_passages", passages)

    try:
        llm = generate(question, passages)
    except InstructorRetryException as e:                    # name depends on version
        log.warning("validation failed after retries", extra={"errors": str(e)})
        return refusal("citation_validation_failed", passages)

    if not llm.sufficient_evidence:
        return refusal("model_reported_insufficient", passages,
                       missing=llm.missing_information)

    return build_answer(llm, passages)
```

`build_answer`:
1. Map each label in each claim to its passage ID.
2. Build `citations` from the labels actually used (not all 5 passages).
3. Join claim statements into `answer`, keeping the inline `[S#]` labels.
4. Attach source metadata (`source_uri`, page, section) to each citation.

`refusal` always returns `answer=""`, `claims=[]`, `citations=[]`, plus the reason. Log the question, the top 5 passage IDs with scores, and the reason, because refusals are the cases you will want to read later.

## Step 6: FastAPI

```python
from contextlib import asynccontextmanager
from fastapi import FastAPI

@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = make_pool(settings.database_url)
    app.state.reranker = Reranker(settings.reranker_model)
    yield
    app.state.pool.close()

app = FastAPI(title="Truth Gate", lifespan=lifespan)
```

Endpoints:

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | DB reachable, reranker loaded, chunk counts per strategy |
| POST | `/search` | Retrieval only, with ranks and scores |
| POST | `/ask` | Full pipeline, returns `AskResponse` |
| GET | `/passages/{passage_id}` | Full passage text and source, so a client can show what was cited |

Use `response_model=AskResponse` on `/ask` so FastAPI validates your own output too. Add a `request_id` and `latency_ms` to every response.

Try it:

```bash
curl -s localhost:8000/ask -H 'content-type: application/json' \
  -d '{"question": "How many days of leave can be carried forward?", "debug": true}' | jq
```

## Step 7: tests

Unit tests (no network):

- `test_contract.py`: build `LLMAnswer` from dicts with `model_validate(data, context={"passages": {...}})` and check that each rule raises: unknown label, missing inline label, quote not in passage, claims present with `sufficient_evidence=false`, no claims with `sufficient_evidence=true`. Check one valid case passes.
- `test_gate.py`: mock the retriever and generator. Check each refusal path returns empty `answer`, `claims` and `citations` with the right reason, and that a valid answer maps labels to the right passage IDs.

LLM tests (`@pytest.mark.llm`):

- `test_abstention.py`: for each unanswerable question in the eval set, `/ask` returns `status == "insufficient_evidence"` and `citations == []`.
- For 3 answerable questions, `status == "answered"` and every citation's `passage_id` is one of the retrieved passage IDs.

## Checkpoint test

You pass Day 3 when all of these are true:

1. `/ask` returns JSON that validates against `AskResponse` for every eval question.
2. For every unanswerable question in your eval set, the response has `status = insufficient_evidence` and `citations = []`.
3. For answered questions, every claim has at least one citation, every citation maps to a retrieved passage, and every quote exists in its passage.
4. You can show one near-miss question (topic in your documents, fact not in them) and the refusal it got, with the reason.
5. The prompt never contains more than `RERANK_TOP_N` passages. Check with `debug=true`.
6. `uv run pytest -q` passes.

## What to submit

Repo link, the output of `scripts/eval.py`, one answered and one refused `/ask` response as JSON, and one sentence on how you set `RERANK_MIN_SCORE`.
