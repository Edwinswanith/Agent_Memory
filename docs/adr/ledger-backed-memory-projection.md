# ADR: Verified-head append acceleration and rebuildable memory projection

Date: 2026-08-25

Status: Accepted for the local reference slice

## Decision

Keep the canonical event ledger authoritative and make current memory plus search a disposable
SQLite projection in a separate database.

The append hot path may reuse a namespace head only when:

1. this ledger instance previously verified the namespace from genesis;
2. SQLite `PRAGMA data_version` has not changed since that verification; and
3. the persisted namespace/epoch head position and hash still match the cached head.

If any condition fails, append performs full verification before writing. Full `verify`, replay,
history, and projection rebuild always verify from genesis.

The projection applies ledger positions consecutively and stores current text plus complete source
provenance. `memory.corrected` replaces only projected current state. `memory.forgotten` removes the
record from search but retains its ledger events. Startup and explicit `rebuild()` recreate one
namespace from verified replay.

FTS5 candidate generation includes a SHA-256 namespace partition token and the relational lookup
rechecks the exact namespace before ranking. Queries are tokenized and quoted rather than passed to
FTS syntax. Candidate count is bounded and ranking uses a deterministic BM25-style score. Exact-term
candidate supplements reduce the chance that a rare identifier is displaced by common terms.

## Why

Full preflight on every append preserved integrity but produced a 10.69x final-20/first-20 median
growth ratio at 200 events. A mutable vector or FTS index as the only record would be fast but would
lose the project's strongest property: independently replayable evidence.

This split preserves both paths:

- normal writes and recall use a small verified head and rebuildable projection;
- audits and recovery retain canonical bytes, event hashes, and full replay.

## Measured result

Across five fresh 200-record runs on the reference Apple M1 machine:

- durable write median-of-medians: 0.503 ms;
- final-20/first-20 append growth median: 0.62x;
- lexical search median-of-medians: 0.443 ms;
- top-1/top-5 synthetic recall: 100%/100%;
- namespace leaks: zero;
- correction and tamper checks: 5/5 each.

These are primitive local measurements, not LoCoMo or LongMemEval results.

## Consequences and residual risks

- A commit by another SQLite connection invalidates the hot head and restores full verification.
- Code with privileged access to the ledger object's private connection remains inside the trusted
  computing base. Signed checkpoints or external anchors are required against privileged rewrite.
- Ledger append and projection apply are separate database transactions. A crash can leave the
  projection behind; explicit/startup rebuild recovers, but automatic checkpoint catch-up and lag
  telemetry are still required.
- Projection schema migrations and multi-process projection workers are not implemented.
- Retrieval is lexical. Semantic paraphrase, valid-time/as-of state, entity retrieval, hybrid
  fusion, and graph traversal remain follow-on projections.
- The context compiler enforces a character budget and conservative token estimate, not an exact
  provider tokenizer budget.

## Rejected alternatives

- **Stop verifying on append:** rejected because a corrupted tail could be extended silently.
- **Verify from genesis on every append:** rejected for sustained quadratic total work.
- **Make the projection canonical:** rejected because corrections, index bugs, and backend changes
  would destroy independently verifiable history.
- **Put projection tables inside the strict ledger schema:** rejected to keep canonical schema
  validation and rebuildable derived state operationally separate.
