# Ledger-backed memory slice evaluation

## Capability target

Turn the immutable SQLite ledger into a usable local memory layer without weakening its evidence
boundary. The canonical ledger remains the source of truth; latest-state and search indexes are
derived, namespace-scoped projections that can be rebuilt from verified replay.

## Test cases

| ID | Capability | Pass condition |
|---|---|---|
| LBM-01 | Hot append scaling | After one verified append, later same-process appends do not replay the full chain; a 200-event benchmark has last-20/first-20 median growth below 2.0x on the test machine. |
| LBM-02 | Tamper fallback | Any commit from another SQLite connection invalidates the trusted head and the next append performs full verification, rejecting changed history before writing. |
| LBM-03 | Concurrent writers | Separate ledger instances preserve one contiguous hash chain and never trust another connection's unverified head. |
| LBM-04 | Latest-state correction | A correction replaces the searchable current value, keeps the old event in verified history, and exposes the correction event as provenance. |
| LBM-05 | Logical forgetting | A forget event removes a memory from current search while retaining auditable history. |
| LBM-06 | Deterministic rebuild | Deleting the projection and rebuilding from verified replay yields the same current records and search results. |
| LBM-07 | Namespace isolation | Search is scoped before ranking and returns zero records from another namespace, including adversarial exact-token matches. |
| LBM-08 | Safe lexical query | Punctuation and FTS operators in user queries are treated as text and cannot alter scope or crash search. |
| LBM-09 | Provenance | Every result includes memory ID, source event ID/hash, ledger epoch/position, source type, actor, trust, event time, and transaction time. |
| LBM-10 | Context budget | Compiled context is explicitly marked untrusted, includes provenance, never exceeds the requested character budget, and reports omitted evidence. |
| LBM-11 | Retry convergence | Retrying an operation with the same operation ID returns the original ledger event and leaves exactly one projected current record. |
| LBM-12 | Failure recovery | If projection state is missing or stale, an explicit rebuild recovers solely from verified ledger events. |

## Regression gates

- Existing canonical serialization, schema validation, idempotency, replay, concurrency, and
  tamper-detection tests continue to pass.
- `ruff check`, `ruff format --check`, strict `mypy`, and the project coverage threshold pass.
- Competitive report distinguishes local measurements from architectural/vendor claims.

## Deliberate tradeoffs in this slice

- FTS5 lexical retrieval is the zero-dependency baseline. Semantic embeddings, reranking, graph
  traversal, and LLM extraction remain pluggable follow-on channels rather than new canonical
  truth sources.
- The append cache trusts only a head previously verified by the same process. SQLite
  `data_version` invalidates it after commits from other connections; full replay remains the audit
  path. A privileged process with direct access to the ledger's private connection remains outside
  this adapter's trust boundary.
- Forgetting is logical in the current projection. Physical erasure requires an explicit epoch
  transition and external-anchor policy.
