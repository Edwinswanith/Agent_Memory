# Memory-layer critique remediation report

Date: 2026-08-25

## Outcome

All three disqualifying defects were reproduced on the prior `main` implementation and addressed
in code. The repaired engine no longer bricks a namespace on a duplicate ID, independent worker
projections catch up from canonical ledger checkpoints, and semantic retrieval is available behind
an asymmetric embedder interface with reciprocal-rank fusion.

This work does **not** establish market leadership. The live paraphrase result improved materially
at top-3 but remains weak at top-1, and remote embeddings add substantial latency. The honest result
is: the storage/recovery design is now viable for further evaluation; retrieval quality is not yet
best-in-class.

## Defects reproduced and fixed

| Defect | Before | After | Regression evidence |
|---|---|---|---|
| Duplicate `memory_id` | Second `remember` appended position 2, projection raised, and a fresh rebuild failed permanently | `remember` on an active ID emits `memory.corrected`; legacy duplicate observations upsert during projection | Fresh projection opens and returns the corrected value |
| Independent workers | Worker B with a separate projection appended successfully, then raised on its stale position | Open/read/write paths validate the persisted position/hash checkpoint and apply only the verified ledger suffix | Two sequential workers with separate projection files see each other's writes |
| Paraphrase retrieval | Peanut-allergy fact returned no result for “Any food restrictions…” | Optional document/query embeddings are stored as disposable projection data and fused with lexical ranks using RRF | Peanut-allergy fact ranks first in deterministic and live Gemini tests |
| Crash gap | Durable ledger event could remain absent from projection until an explicit full rebuild | Startup and normal operations perform incremental suffix catch-up | Direct ledger append is visible after reopening the existing projection |
| Invalid projection event | One domain-invalid memory event stopped rebuild forever | Invalid memory mutations are quarantined with position, event ID/hash, and reason; checkpoint still advances | Later valid events remain writable and searchable |
| Projection backend outage after append | Caller could receive a generic failure for a committed write | Write returns a canonical receipt and exposes `projection_lagging`; later `synchronize()` recovers | Fault-injection test verifies persisted receipt then catch-up |

## Architecture changes

1. **Incremental ledger suffix verification.** `replay_from()` validates the projection checkpoint
   against its canonical ledger row, verifies every subsequent event and the persisted head, then
   returns only that suffix. `verify()` remains the explicit genesis-to-head audit.
2. **Projection as a total, disposable view.** Duplicate observations are deterministic upserts.
   Invalid corrections/forgets are quarantined rather than allowed to veto canonical history.
3. **Asymmetric semantic provider boundary.** Providers implement `embed_document()` and
   `embed_query()`. Vectors are normalized and stored only in the projection. Provider exceptions,
   invalid dimensions, non-finite values, and zero vectors fall back to lexical retrieval.
4. **Hybrid retrieval.** SQLite FTS5 supplies lexical ranks; semantic cosine ranks are fused with
   reciprocal-rank fusion. Semantic-only candidates can enter the result set.
5. **Real Gemini adapter.** `GeminiEmbeddingProvider` uses the current `embedContent` REST method,
   separate query/document instructions, configurable dimensions, a fixed HTTPS origin, and an API
   key header. Google currently documents `gemini-embedding-2` as its latest multimodal embedding
   model and recommends asymmetric query/document formatting for retrieval:
   [Gemini embeddings documentation](https://ai.google.dev/gemini-api/docs/embeddings).
6. **Real tool-calling adapter.** `ToolCallingMemoryAdapter` publishes schemas and dispatches
   `memory_remember`, `memory_search`, and `memory_compile_context` without allowing model-selected
   namespaces, actors, source authority, or trust labels.

## Measured scaling

One local run used common-token queries specifically to stress candidate growth:

| Memories | Median write | Median common-token search | Checkpoint reopen | Audited `history()` |
|---:|---:|---:|---:|---:|
| 500 | 0.491 ms | 1.233 ms | 2.069 ms | 49.033 ms |
| 10,000 | 0.406 ms | 26.669 ms | 1.700 ms | 461.426 ms |

Interpretation:

- Incremental projection open removes the previous 1.16-second 10k-event startup replay; the
  measured current open is 1.7 ms.
- Native FTS5 ranking through a bounded rank subquery reduces the reported 10k common-token search
  from 54 ms to 26.669 ms on this run. Search is still corpus/query-distribution sensitive.
- Writes remain flat in this run after caching schema validation by SQLite `schema_version`.
- `history()` deliberately performs a full authenticated audit and is still linear. It improved
  from the critique's 744 ms to 461.426 ms here, but the complexity problem is not solved.

These are single-machine microbenchmarks, not service-level objectives.

## Baseline and live semantic comparison

The replacement evaluation uses 12 private facts, an exact query for each fact, and a separately
written paraphrase. All systems receive the same fact corpus and top-k budget.

| System | Exact top-1 | Paraphrase top-1 | Paraphrase top-3 | Median query latency |
|---|---:|---:|---:|---:|
| Minimal JSON token overlap | 100.00% | 33.33% | 33.33% | Not instrumented |
| Agent Memory lexical | 100.00% | 33.33% | 33.33% | 0.244 ms |
| Agent Memory + Gemini hybrid | 100.00% | 41.67% | 75.00% | 586.301 ms |

The exact-token test confirms the critique: the earlier 100% result did not distinguish this engine
from a tiny baseline. The paraphrase test does distinguish the hybrid channel at top-3 (+41.67
percentage points), but top-1 improves only 8.34 points. Several pronoun-heavy queries place the
correct fact at ranks 2–4 in the semantic channel. The peanut-allergy query ranks first.

That first run was followed on 2026-08-26 by an isolated, pinned comparison with LangGraph `1.0.9`
and Mem0 `2.0.19`. With identical cached Gemini vectors, both vector stores and the dense reference
returned all 12 paraphrases at rank 1. Agent Memory hybrid returned 5 at rank 1 and 9 in the top 3.
The comparison demonstrates that current equal-weight RRF harms this corpus relative to dense-only
retrieval. See [CROSS_TECHNIQUE_BENCHMARK_REPORT.md](CROSS_TECHNIQUE_BENCHMARK_REPORT.md); this small
diagnostic still does not replace LongMemEval or support a broad superiority claim.

## What is genuinely differentiated now

- Canonical history is hash-chained and fully auditable while retrieval indexes and embeddings are
  disposable and recoverable.
- A committed write is not reported as failed merely because the projection is temporarily behind.
- Namespace and source authority come from trusted harness state, not model tool arguments.
- Semantic providers can be changed without changing canonical bytes or rebuilding the ledger.
- The zero-dependency lexical path remains usable when Gemini is unavailable.

These are meaningful reliability and governance differences. They do not compensate for poor
retrieval; task success remains the primary promotion gate.

## Remaining gaps, in priority order

1. **Top-1 semantic quality:** 41.67% is unacceptable for a best-memory claim. Add a held-out suite
   with at least 100 paraphrases, query context, abstention labels, hard same-entity distractors, and
   a reranking experiment. Target at least 80% top-1 before any quality claim.
2. **Semantic latency and cost:** 586 ms median is synchronous network latency. Add query-vector
   caching, batch document embeddings, explicit reindexing after provider/model changes,
   timeouts/telemetry, and a local embedding option.
3. **Vector scaling:** the reference SQLite semantic channel scans stored vectors. Add a measured
   ANN adapter only after quality gates select the embedding model.
4. **Audited history cost:** retain `history()` as the strong full-audit API, and add a separately
   named indexed history view with an explicit checkpoint trust contract.
5. **Concurrent state races:** duplicate observations converge, but correction/forget races need
   expected-source-hash preconditions and adversarial multi-process tests.
6. **Projection operations:** a boolean lag signal is insufficient for production. Add lag depth,
   last error class, catch-up duration, quarantine counts, and health endpoints.
7. **Adapter lifecycle:** the tool adapter is synchronous and uses one trusted `AppendContext` per
   engine. Add async dispatch and per-call authenticated actor/trust contexts without exposing them
   to the model.
8. **Neutral competitors:** the first pinned JSON, LangGraph, Mem0, and local-engine retrieval run
   is complete. Next run LangMem/Hindsight and this engine on standard held-out tasks with the same
   model, token budget, and dollar budget, then report cost per successful task.

## Verification

- 298 tests passed; one documented Python-version-specific skip.
- 91.08% branch-aware coverage, including 100% on the critical-ledger coverage manifest.
- Ruff lint and format, strict mypy, and Bandit pass.
- Reproduction and replacement gates are specified in
  [resilient-hybrid-memory.md](.Codex/evals/resilient-hybrid-memory.md).
- Machine-readable measurements are in
  [resilient-hybrid-memory-2026-08-25.json](.Codex/evals/results/resilient-hybrid-memory-2026-08-25.json).
