# Evaluation

You cannot tell whether a change helped without a fixed set of questions. Write the set before you look at search results, so you test the system rather than the questions it already handles.

## Golden question set

`eval/questions.jsonl`, one JSON object per line:

```json
{"id": "q001", "question": "How many days of earned leave can be carried forward?", "answerable": true, "expected_document_id": "leave-policy-2024", "must_contain": "carried forward up to a maximum of 10 days", "type": "paraphrase"}
{"id": "q014", "question": "What does error code E-4031 mean?", "answerable": true, "expected_document_id": "api-errors", "must_contain": "E-4031", "type": "exact_term"}
{"id": "q021", "question": "What is the paternity leave policy?", "answerable": false, "note": "Policy covers earned and sick leave only", "type": "near_miss"}
{"id": "q025", "question": "Who won the 2022 football world cup?", "answerable": false, "type": "off_topic"}
```

Fields:
- `answerable`: whether the documents contain the answer
- `expected_document_id` and `must_contain`: a short exact string that appears in the correct passage. Matching on text, not on passage ID, keeps the set valid across chunking strategies
- `type`: helps you see which kind of question breaks

## What to include

Aim for 30 questions by Thursday, at least 20 by Tuesday evening.

| Type | Count | Why |
|---|---|---|
| `paraphrase`: asks in different words than the document | 8 | Tests dense retrieval |
| `exact_term`: contains a code, clause number, product name | 5 | Tests BM25 |
| `table`: answer is in a table cell | 3 | Tests parsing |
| `multi_passage`: needs 2 passages | 2 | Tests reranking and citation of multiple sources |
| `near_miss`: topic is in the documents, the specific fact is not | 7 | The hardest refusals, and the ones that matter most |
| `off_topic`: nothing to do with the documents | 3 | Tests the pre-gate |
| `false_premise`: assumes something the documents contradict | 2 | Tests whether the model goes along with the question |

Near-miss questions are where systems invent answers, because retrieval returns relevant-looking passages. Spend most of your effort writing these.

## Metrics

### Retrieval (Tuesday onwards, answerable questions only)

- hit@k: share of questions where a top-k passage is from `expected_document_id` and contains `must_contain`
- MRR@10: mean of 1 / rank of the first correct passage (0 if not in top 10)
- Broken down by retriever mode (dense, BM25, hybrid) and by question type

### Generation and gate (Thursday onwards)

| Metric | Definition | Target for Week 1 |
|---|---|---|
| Correct refusal rate | Unanswerable questions with `status = insufficient_evidence` | 100% on your set |
| False refusal rate | Answerable questions that were refused | As low as you can get it; report it honestly |
| Citation validity | Citations whose `passage_id` was in the retrieved set | 100% by construction |
| Quote match rate | Citations whose quote is found in the passage | 100% by construction |
| Expected source cited | Answered questions whose citations include a passage containing `must_contain` | Report it |
| Retry rate | Answers that needed 1 or more Instructor retries | Report it |
| p50 and p95 latency | Per stage and total | Report it |

Citation validity and quote match are guaranteed by the validators, so a value below 100% means a bug in the gate, not a model problem.

The two refusal numbers pull against each other. A system that refuses everything scores 100% on correct refusals. Always report both.

## Scripts

`scripts/compare_chunking.py` (Tuesday): runs retrieval only, for every strategy and mode, prints the hit@5 and MRR@10 table, and lists the questions each configuration missed.

`scripts/eval.py` (Thursday): calls `/ask` with `debug=true` for every question and writes `eval/results/<timestamp>.jsonl` plus a summary:

```
Questions: 30 (21 answerable, 9 unanswerable)

Retrieval  hit@5 (answerable)        18/21  0.86
Gate       correct refusals           9/9   1.00
           false refusals             3/21  0.14
           expected source cited     16/18  0.89
           citation validity        41/41  1.00
           quote match              41/41  1.00
           retries                    4/30
Latency    p50 2.1s   p95 3.8s

By refusal reason
  no_relevant_passages          3
  model_reported_insufficient   8
  citation_validation_failed    1

Failures
  q007 answerable, refused (model_reported_insufficient): top passage hr-faq:pp:0041 rerank 0.71
  ...
```

The numbers above show the format only. Use your own.

## How to read failures

For every failure, decide which layer broke before changing anything:

1. Was the correct passage in the top 50 after RRF? If not, it is parsing, chunking or retrieval.
2. Was it in the top 5 after reranking? If not, it is the reranker or the top-N.
3. Was it in the prompt and the model still refused or answered wrongly? Then it is the prompt or the contract.
4. Did validation reject a correct answer? Then a validator is too strict (often the quote check on whitespace or punctuation).

Change one thing, rerun the eval, compare. Keep the old results file so you can show the change in your ADR.
