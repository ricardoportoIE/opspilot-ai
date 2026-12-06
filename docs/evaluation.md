# Refund enquiry evaluation

Run date **6 December 2026** using `refund-enquiries-v1` with the `fake` provider.
Chat model `fake-evidence-selector-v1` and prompt `refund-evidence-v1`. Embedding model `fake-word-hash-128-v1` (128 dimensions).

The same labelled enquiries ran with PostgreSQL full-text search and hybrid reciprocal rank fusion. Each mode could return up to five chunks. The two rankings share the measured local MCP lookup time per case.
The development and holdout files were scored separately. Cost covers the provider for completed cases.

| Mode | Split | n | Evidence recall@5 | Supported citations | Correct abstention | Correct tool calls | Enquiry success | p50 ms | p95 ms | Cost USD | Scope violations |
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

A missing decision clause causes abstention. The citation support rate uses cases with returned citations. Evidence recall includes all cases with labelled evidence, including misses. The scope count covers unexpectedly accessible reservations or unsupported evidence.

The fake provider reports zero vendor cost and exercises the same retrieval and MCP read paths. Live model quality and total live-provider cost were not measured in a fake run. These synthetic cases assess enquiries. The separate PostgreSQL and browser tests cover approval, duplicate prevention and execution recovery.

## Run notes

A preliminary run with a five-second MCP timeout missed two valid lookups under local load. The recorded run used the updated ten-second default and passed the tool and scope checks. Full-text misses came from requiring query terms that the verified passages did not all contain. Hybrid retrieval recovered those passages in the labelled run.
