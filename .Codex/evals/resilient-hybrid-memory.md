# Resilient hybrid memory evaluation

## Capability target

Make the ledger-backed memory layer safe under ordinary updates and multi-worker use, then measure
retrieval on meaning-preserving paraphrases instead of queries copied from stored text.

## Required gates

| ID | Capability | Pass condition |
|---|---|---|
| RHM-01 | Duplicate-ID update | A second `remember` for one memory ID becomes a correction, persists once, and a fresh projection rebuilds successfully. |
| RHM-02 | Independent worker catch-up | Two engines with separate projections over one ledger can write sequentially; both converge before read/write operations. |
| RHM-03 | Crash-gap recovery | An event durably appended without a projection update is applied automatically on the next open. |
| RHM-04 | Incremental open | A current projection opens from its persisted position/hash checkpoint without calling full ledger replay. |
| RHM-05 | Projection quarantine | A canonical event that is irrelevant or invalid for current-memory projection advances the checkpoint and is inspectable without wedging later events. |
| RHM-06 | Semantic interface | Embeddings are optional derived data supplied behind a typed provider interface; provider failure cannot block canonical writes. |
| RHM-07 | Hybrid retrieval | Lexical and semantic ranks are fused with reciprocal-rank fusion; the peanut-allergy fact ranks first for a food-restrictions paraphrase. |
| RHM-08 | Honest baseline | The same paraphrase cases run against a small JSON/token-overlap baseline and the engine; exact-token and paraphrase results are reported separately. |
| RHM-09 | Scale disclosure | Open, write, history, and common-token search are measured beyond 200 records; full-audit operations are labeled separately from hot-path operations. |

## Non-goals and truth boundaries

- Incremental catch-up validates the checkpoint row and every event after it. `verify()` remains the
  explicit genesis-to-head audit and is required when the threat model includes historical database
  tampering.
- Semantic vectors are disposable projection data, never canonical truth. A missing or failing
  provider falls back to lexical retrieval.
- A deterministic test embedder proves channel and fusion behavior, not production semantic
  quality. Provider-specific task quality must be reported with the exact model and dataset.
