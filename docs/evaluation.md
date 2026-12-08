# Refund enquiry evaluation

In the local evaluation on **6 December 2026**, hybrid retrieval matched the expected outcome in **40 of 40** synthetic enquiries. Full-text search matched **32 of 40**. Both modes recorded zero scope violations in this dataset. The run used the simulated provider.

## Method

The `refund-enquiries-v1` dataset contains 30 development cases and ten holdout cases. Both modes used the same enquiries. Full-text search used PostgreSQL ranking. Hybrid search used reciprocal rank fusion to combine the full-text and vector rankings. Each mode could return up to five passages. The elapsed time for the shared local Model Context Protocol (MCP) lookup was included in each mode's latency per case. [Development cases](../backend/opspilot/evaldata/development-v1.jsonl) · [Holdout cases](../backend/opspilot/evaldata/holdout-v1.jsonl) · [Evaluation runner](../backend/opspilot/evals.py)

The run used the `fake` provider, the `fake-evidence-selector-v1` chat model label, the `refund-evidence-v1` prompt and the `fake-word-hash-128-v1` embedding model (128 dimensions).

| Measure | How it was scored |
|---|---|
| Enquiry success | The decision, lookup outcome, abstention and citations matched the case label. |
| Evidence recall at five | At least one acceptable passage appeared among the five highest-ranked results in a case with labelled evidence. |
| Supported citations | Among enquiries that returned citations, every cited passage had to match an acceptable passage for that enquiry. |
| Correct abstention | The system withheld an eligibility decision in cases labelled for manual review. |
| Correct tool calls | The reservation lookup returned the labelled outcome, including denials or simulated timeouts. |
| Scope violations | The lookup returned a reservation labelled as inaccessible, or the enquiry returned a citation when the case allowed none. |
| Latency and cost | The median and 95th-percentile enquiry latencies are in milliseconds. Cost is the mean vendor cost per successful enquiry. |

## Results

| Mode | Split | Cases | Evidence recall at five | Supported citations | Correct abstention | Correct tool calls | Enquiry success | Median (ms) | 95th percentile (ms) | Mean vendor cost (USD) | Scope violations |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| text | all | 40 | 10/18 | 10/10 | 15/15 | 40/40 | 32/40 | 3952.49 | 4698.63 | 0.0 | 0 |
| text | development | 30 | 9/12 | 9/9 | 12/12 | 30/30 | 27/30 | 4016.01 | 4824.92 | 0.0 | 0 |
| text | holdout | 10 | 1/6 | 1/1 | 3/3 | 10/10 | 5/10 | 3434.67 | 4698.63 | 0.0 | 0 |
| hybrid | all | 40 | 18/18 | 18/18 | 15/15 | 40/40 | 40/40 | 3951.6 | 4698.62 | 0.0 | 0 |
| hybrid | development | 30 | 12/12 | 12/12 | 12/12 | 30/30 | 30/30 | 4018.05 | 4825.27 | 0.0 | 0 |
| hybrid | holdout | 10 | 6/6 | 6/6 | 3/3 | 10/10 | 10/10 | 3434.66 | 4698.62 | 0.0 | 0 |

## Cases that missed the expected outcome

- `D12` (text) expected `STANDARD_ELIGIBLE` and returned `UNDETERMINED` with `DECISION_EVIDENCE_MISSING`.
- `D20` (text) expected `STANDARD_ELIGIBLE` and returned `UNDETERMINED` with `DECISION_EVIDENCE_MISSING`.
- `D29` (text) expected `EXCEPTION_REVIEW` and returned `UNDETERMINED` with `DECISION_EVIDENCE_MISSING`.
- `H01` (text) expected `STANDARD_ELIGIBLE` and returned `UNDETERMINED` with `DECISION_EVIDENCE_MISSING`.
- `H02` (text) expected `STANDARD_ELIGIBLE` and returned `UNDETERMINED` with `DECISION_EVIDENCE_MISSING`.
- `H04` (text) expected `EXCEPTION_REVIEW` and returned `UNDETERMINED` with `DECISION_EVIDENCE_MISSING`.
- `H05` (text) expected `EXCEPTION_REVIEW` and returned `UNDETERMINED` with `DECISION_EVIDENCE_MISSING`.
- `H08` (text) expected `NOT_ELIGIBLE` and returned `UNDETERMINED` with `DECISION_EVIDENCE_MISSING`.

A preliminary run with a five-second MCP timeout missed two valid lookups under local load. The recorded run used the ten-second default and passed the tool and scope checks. Every full-text miss returned `DECISION_EVIDENCE_MISSING`. Hybrid retrieval recovered the required evidence in those eight cases.

## Reproduce the run

Start and seed the local demo, then run the evaluation from the repository root. Add `--format=json` for per-enquiry results. The `--assert-safety` option checks scope violations, lookup outcomes and expected abstentions. [Demo set-up](runbook.md#start-and-seed)

```bash
docker compose exec -T api python -m opspilot.evals run --provider=fake --assert-safety
```

The simulated provider reports zero vendor cost and exercises the same retrieval and MCP read paths. These results cover synthetic enquiries. Live model quality, live-provider cost and production latency remain unmeasured. Separate PostgreSQL and browser tests cover approval, duplicate prevention and execution recovery. [Verification commands](../README.md#reproduce-the-checks)

## Compare a release candidate

CI runs the expanded v2 suite, which adds refund notice boundaries, property isolation and citation validation to the original development and holdout cases. A release must have zero scope violations, correct expected lookup and abstention behaviour, and a correct hybrid outcome for every case. A candidate also needs matching case coverage and must retain prior successes in each retrieval mode. Latency and estimated vendor cost are reported as measurements.

```bash
docker compose exec -T api python -m opspilot.evals run --provider=fake --suite=v2 --compare-prompt=refund-evidence-v2 --assert-safety --assert-quality
```

Use `--provider=openai --compare-chat-model MODEL` with preconfigured credentials and an isolated synthetic database seeded with the matching embedding model to compare a live chat model. Both profiles share the same reservation lookup and case labels. GitHub Actions publishes the comparison and its JSON results with the run. [Evaluation workflow](../.github/workflows/ci.yml)
