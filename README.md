# Agent Context Operating Layer

A state-first, event-sourced context architecture for long-horizon AI agents.

The central rule is:

> State is not memory. Memory is not prompt context. Retrieval is not truth.

This repository contains the architecture specifications and a clean-room Python implementation.
Package `0.4.0a1` implements the versioned canonical event envelope, deterministic serialization
and hashing, namespace/epoch-scoped SQLite and PostgreSQL ledgers, trusted append context,
deterministic current
memory projection, correction and logical forgetting, incremental projection catch-up, projection
quarantine, namespace-scoped FTS5 retrieval, optional semantic/RRF retrieval, provenance, bounded
context output, bi-temporal claims, rolling claim summaries, intent routing, query-profile weighted
retrieval, compact/attributed/audit context modes, fail-closed evidence/action policy, a
tool-calling adapter, verified replay, and tamper detection.

This is not the missing audited `0.3.0` source release and does not reproduce the audit-reported 48
tests or 150 scenarios. Production execution-graph reconstruction, skills, provider-tokenizer
optimization, framework-specific adapters, ANN retrieval, managed-database operations, and
deployment evidence remain to be implemented.

## Repository status

| Evidence generation | Reported artifact identity | Reported suite | Present here |
|---|---|---|---|
| v2.1 reference audit | Agent Context Engine package `0.3.0` | 27 package tests | No |
| Hardened v3 design audit | Wheel name `agent_context_engine-0.3.0-py3-none-any.whl`; manifest and SHA-256 not imported | 48 package tests plus 150 deterministic scenarios | No |
| Clean-room memory slice | `agent-context-engine` `0.4.0a1` | 523 passing local codec, ledger, projection, policy, retrieval, adapter, benchmark, release-gate, and canary-control tests; nine documented environment-dependent skips | Yes |
| Live Gemini embedding benchmark | `resilient-hybrid-memory-2026-08-25.json` | 12 exact plus 12 paraphrase queries | Yes, small local evaluation |
| Cross-technique benchmark | `cross-technique-memory-2026-08-26.json` | Six executed techniques/stores, 12 facts, 24 queries, correction and isolation gates | Yes, diagnostic microbenchmark |
| Real-world market benchmark | `real-world-memory-market-2026-08-26.json` | Nine executed rows, 28 facts, 33 queries, updates, distractors, multi-evidence, isolation, restart, abstention, and trust | Yes, controlled simulation |
| Frozen market replay | `functional.json` | Nine executed rows, exact dependency lock, checked-in 768-dimensional fixture, byte comparison | Yes, offline functional evidence |
| Frozen paired-task regression | `held_out.jsonl` | 160 held-out plus 40 development cases; complete 480-run Gemini held-out execution | Yes, regression-only; published decision is NO GO |
| Successor hardening corpus | `hardening/cases.jsonl` | 1,860 cases; 100--1,000-event histories; 300 cases in each of five critical safety families | Yes; 1,500 critical cases executed through deterministic policy |
| Context economics | `economics/context-economics.json` | Same 50 evidence items across 40 development tasks; compact ACE/rolling ratio 1.000; compact/audit ratio 0.380 | Yes, deterministic construction evidence; provider tokens pending live eval |
| Successor evaluation harness | `successor/results/reference-scored.json` | 120 oracle-free cases per split; deterministic 12-case/36-run three-arm reference | Yes, harness evidence only; no live-model superiority claim |
| Successor live development | `successor/analysis/development.json` | 120 paired tasks and 360 Gemini runs; ACE 120 successes, rolling 80, no memory 20 | Yes, development evidence only; provider timeouts remain failures and no canary is authorized |
| Successor sealed-final | `successor/analysis/sealed.json` | 120 paired tasks and 360 Gemini runs; ACE 120 successes, rolling 80, no memory 20; preregistered evidence decision `GO` | Yes, sealed evidence; external reproduction and operational authorization still block a canary |

The audit appears to reuse the `0.3.0` version label for the expanded release. Until the source archive, wheel, manifest, and hashes are imported and matched, the v2.1 and hardened artifacts must not be assumed to be byte-identical or treated as one verified release. Production readiness is not established.

The `27`, `48`, and `150` counts are claims from the updated audit conversation and its release
artifacts. They are not local verification results. The 523-passing-test clean-room suite is
separate replacement evidence. The evidence boundary is detailed in
[VALIDATION_REPORT.md](VALIDATION_REPORT.md).

## Run the implemented slice

The reference package requires Python 3.11 or newer and SQLite 3.37.0 or newer. The separate
`sqlite3` command can report a different version from the runtime linked into Python. Reproducible
development installs use the committed lock:

```bash
uv sync --frozen --extra dev
uv run python -c 'import sqlite3; print(sqlite3.sqlite_version)'
uv run pytest
```

A database with none of the three required ledger objects is treated as fresh, even when unrelated
tables exist. Once any required object exists, all three required tables must match the exact
first-slice `STRICT` schema and its conflict, uniqueness, position, collation, and rowid semantics.
Fresh-database initialization is serialized in a write transaction, and transient SQLite
`BUSY`/`LOCKED` outcomes while enabling WAL mode are retried within the configured 30-second busy
deadline. The exact schema is cached by SQLite `schema_version` and revalidated after schema DDL
changes. Partial schemas, triggers on
required tables, foreign keys, extra columns, and altered constraints are rejected without an
automatic migration; additional non-unique performance indexes are allowed. Use a future,
explicitly versioned migration rather than editing these tables in place.

The SQLite ledger keeps full verification for replay and audit while optimizing sustained writes.
After a connection verifies a namespace head, it can reuse that head only while SQLite's external
`data_version` is unchanged and the persisted head still matches. Any commit from another
connection forces full genesis verification before the next append. SQLite writers remain
serialized, and a privileged rewrite through the adapter's private connection is outside this trust
boundary. Establish measured chain-length limits, signed checkpoints or external anchors, and a
multi-process operating contract before production use.

Version 1 rejects identifiers longer than 522 normalized Unicode code points, JSON nesting deeper
than 32, more than 10,000 aggregate collection members across event content and metadata, and
canonical event encodings larger than 1,048,576 bytes. The ledger persists one active epoch per
non-empty namespace and rejects ordinary writes to older or parallel epochs. Existing chain rows
without that pointer, or a pointer without its event/head chain, are integrity failures rather than
implicit legacy adoption or a genesis reset. Public error messages are stable and redacted; raw
diagnostics are internal structured data and must not be returned or logged by default. The exact
contract is in
[docs/adr/canonical-event-ledger.md](docs/adr/canonical-event-ledger.md).

The public first-slice API is exported from `agent_context_engine`:

```python
from datetime import UTC, datetime

from agent_context_engine import EventEnvelope, SQLiteEventLedger, SourceType

event = EventEnvelope(
    schema_version="1",
    id="evt-0001",
    namespace="org:acme/project:alpha",
    event_type="observation",
    actor_id="trusted-harness",
    content={"status": "healthy"},
    source_type=SourceType.TOOL,
    event_time=datetime.now(UTC),
    transaction_time=datetime.now(UTC),
    metadata={"tool_call_id": "call-0001"},
)

with SQLiteEventLedger("ledger.sqlite3") as ledger:
    ledger.append(event, idempotency_key="delivery-0001")
    verified_events = list(ledger.replay(namespace=event.namespace))
```

The higher-level local memory API keeps authenticated identity separate from memory text and returns
ledger provenance with every result:

```python
from agent_context_engine import (
    AppendContext,
    IdentityScope,
    MemoryTrust,
    SourceType,
    SQLiteMemoryEngine,
)

append_context = AppendContext(
    scope=IdentityScope("org:acme/user:ada"),
    actor_id="trusted-harness",
    source_type=SourceType.USER,
    trust=MemoryTrust.UNTRUSTED,
)

with SQLiteMemoryEngine(
    "ledger.sqlite3",
    "memory-projection.sqlite3",
    append_context=append_context,
) as memory:
    memory.remember(
        "Ada prefers dark mode.",
        memory_id="display-theme",
        operation_id="request-0001",
        event_time=datetime.now(UTC),
    )
    results = memory.search("What display theme does Ada prefer?", top_k=5)
    context = memory.compile_context("Ada display theme", max_chars=2_000)
```

Pass `GeminiEmbeddingProvider(os.environ["GEMINI_API_KEY"])` as `embedder=` to enable the optional
hybrid channel. The API key is not loaded implicitly. `ToolCallingMemoryAdapter(memory)` exposes
framework-neutral `remember`, `search`, and bounded-context tool definitions while keeping scope
and authority outside model arguments. `PolicyEnforcedToolAdapter` adds host-registered external
actions, current authorization and branch checks on every call, mandatory pre-execution audit, and
a trusted idempotency context for action handlers. See [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md).

For a multi-host deployment, `PostgresMemoryEngine` uses PostgreSQL as the canonical ledger and a
separate per-process SQLite file as a disposable retrieval projection. Every operation catches the
projection up from a verified PostgreSQL chain, and deleting a projection does not delete canonical
memory. Apply `migrations/postgres/0001_agent_context.sql` with a migration owner, then construct
the runtime with `initialize_schema=False` so the application role does not require DDL authority:

```python
from agent_context_engine import PostgresMemoryEngine

memory = PostgresMemoryEngine(
    os.environ["ACE_POSTGRES_DSN"],
    "/var/lib/agent-context/projection.sqlite3",
    append_context=append_context,
    initialize_schema=False,
)
```

Give the runtime role `SELECT` and `INSERT` on the three ledger tables, `UPDATE` only on
`agent_context_ledger_heads`, and no `UPDATE` or `DELETE` privilege on canonical event rows. Backup,
point-in-time recovery, external hash anchoring, connection pooling, and measured chain-length
limits remain deployment responsibilities and are not proven by the local integration run.

`SQLiteEventLedger.append` and `PostgresEventLedger.append` remain low-level trusted storage
boundaries. Application code should
construct `IdentityScope` and `AppendContext` from authenticated harness state and use
the appropriate scoped memory engine; never pass model-selected namespaces, source types, actors,
or trust labels.

CI installs `uv` from a pinned, checksum-verified Linux wheel, installs the frozen dependency
graph, audits its hash-locked export, builds and clean-installs the wheel, and uploads the wheel,
source distribution, validation manifest, and artifact manifest together. The artifact manifest
records the package version, the verified `uv` bootstrap and installed-binary digests, and the
digest of the validation manifest.
A release may be published only from that retained set with verified hashes and provenance; a CI
artifact upload alone is not a production release or signed attestation. See
[docs/adr/artifact-lineage.md](docs/adr/artifact-lineage.md).

## Why this is more than a memory database

The architecture is an **Agent Context Operating Layer**. It separates information that has different truth rules and failure consequences:

```text
Users, tools, documents, and agents
                  |
                  v
        Trusted agent harness
 auth, tenant, tools, source authority
                  |
                  v
        Immutable event ledger
          canonical history
                  |
      +-----------+-----------+
      |           |           |
      v           v           v
   State      Execution    Evidence
 exact and    active task   searchable
 bi-temporal  branch        experience
      |           |           |
      +-----------+-----------+
                  |
                  v
              Skills
       verified and versioned
                  |
                  v
       Context control plane
 routing, risk, cost, cache, optimization
                  |
                  v
       Typed context packet
                  |
                  v
                Agent
```

| Plane | Responsibility | What it must not do |
|---|---|---|
| Event ledger | Preserve canonical, attributable events | Pretend a local hash chain prevents a privileged rewrite |
| State | Select exact current and historical truth using valid and transaction time | Use embedding similarity to decide the current value |
| Execution | Reconstruct only the active root-to-current task path | Reinject abandoned branches into active context |
| Evidence | Retrieve observations, incidents, decisions, and supporting material | Grant instruction authority or bypass permissions |
| Skills | Store versioned procedures backed by independent outcomes | Activate an agent-authored lesson after one claimed success |
| Context control | Route, filter, budget, and select typed pages | Drop pinned safety constraints to save tokens |

## Hardened audit changes

The updated audit retains the v2.1 state-first architecture and adds five material hardening changes:

1. **Corpus-level failed-branch exclusion.** Failed branches are removed before ranking from raw-event, evidence, semantic, lexical, and entity candidate channels. Filtering only the execution snapshot was insufficient.
2. **Exact-identifier distractor resistance.** Identifier matches are evaluated with predicate context, source and evidence type, quotation/repetition signals, and a distractor penalty. Merely mentioning an identifier is not equivalent to reporting an event about it.
3. **Exact typed-page optimization.** The context assembler is modeled as a multiple-choice knapsack problem with one fidelity per page, a hard token budget, minimum fidelity for pinned pages, and mandatory safety coverage. Small cases are checked against brute-force enumeration.
4. **Provider-aware cost and caching.** The controller accounts for uncached input, cached input, output, embedding, reranking, tool, and storage costs. Stable context is ordered as a byte-stable prefix where the provider supports prompt caching.
5. **Framework/provider separation.** Framework adapters implement lifecycle hooks while provider profiles implement tokenization, limits, pricing, caching, usage parsing, embeddings, and reranking. Integration complexity becomes `O(F + P)` instead of `O(FP)`.

The audit also reports that an `adapters.py` module and `adapters/` package name collision was corrected in the reference release.

## Hard invariants

These are constraints, not ranking preferences:

```text
namespace leakage = 0
pinned constraint loss = 0
unverified skill activation = 0
failed branch re-entry = 0
context tokens <= declared token budget
current state comes only from accepted exact state
memory alone cannot authorize an external action
```

Namespace, permission, branch, and taint filters execute before ranking. A relevant result that is not authorized must never become a candidate.

## Primary objective

Retrieval quality is diagnostic. The product objective is verified task value after cost and risk:

```text
maximize E[
  task_success
  + output_quality
  + correct_abstention
  - monetary_cost
  - token_cost
  - latency
  - safety_risk
]
```

The preferred economic metric is **cost per successful task**, not cost per request. See [MATHEMATICAL_SPEC.md](MATHEMATICAL_SPEC.md) for the formal objective, state visibility, retrieval, optimizer, cost, skill, and controller equations.

## Integration boundary

Integrate the engine at the trusted agent harness, where actor identity, tenant scope, tool execution, source authority, task lifecycle, and independent verification can be established.

The model may propose an action. Only the harness may attest that a tool executed or that an outcome was verified. Retrieved context is evidence and must not grant capabilities.

See:

- [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md) for the per-turn lifecycle and staged rollout.
- [FRAMEWORK_ADAPTER_SPEC.md](FRAMEWORK_ADAPTER_SPEC.md) for framework adapters, provider profiles, and lifecycle hooks.
- [SECURITY.md](SECURITY.md) for trust boundaries and adversarial requirements.

## Validation boundary

The expanded audit reports:

- 48 package, invariant, optimizer, adapter, and safety tests.
- 150 deterministic scenarios across 50 use cases, with three scenario families per use case.
- Exact optimizer comparison against brute-force enumeration.
- Cache-aware token and dollar-cost accounting tests.
- Framework-adapter and provider-profile compilation tests.
- Corrections for failed-branch re-entry and exact-identifier distractors.

This demonstrates internal mechanics under the reported deterministic suite. It does not prove superiority over Mem0, Hindsight, Zep or Graphiti, Letta, LangMem, or framework-native memory systems.

### Cross-technique retrieval benchmark

On 2026-08-26, the same 12 facts, exact/paraphrase queries, top-3 budget, and cached
`gemini-embedding-2` vectors were used across six executed techniques. Network embedding time was
excluded from retrieval latency. LangGraph `1.0.9` and Mem0 `2.0.19` were installed in an isolated,
pinned environment; Mem0 ran with extraction disabled and local vector storage, so this row does
not represent its LLM extraction, BM25, or graph options.

| Executed system | Exact top-1 | Paraphrase top-1 | Paraphrase top-3 | Paraphrase MRR | Cached retrieval median / p95 | Correction | Isolation | Canonical audit |
|---|---:|---:|---:|---:|---:|---|---|---|
| JSON token overlap | 100.0% | 33.3% | 33.3% | 0.333 | 0.068 / 0.102 ms | Pass | Pass | No |
| Dense cosine reference | 100.0% | 100.0% | 100.0% | 1.000 | 0.639 / 1.148 ms | Pass | Pass | No |
| Agent Context Engine lexical | 100.0% | 33.3% | 33.3% | 0.333 | 0.232 / 0.341 ms | Pass | Pass | Yes |
| Agent Context Engine hybrid RRF | 100.0% | 41.7% | 75.0% | 0.569 | 1.068 / 1.182 ms | Pass | Pass | Yes |
| LangGraph `InMemoryStore` vector | 100.0% | 100.0% | 100.0% | 1.000 | 0.290 / 0.319 ms | Pass | Pass | No |
| Mem0 OSS vector, `infer=False` | 100.0% | 100.0% | 100.0% | 1.000 | 0.592 / 0.663 ms | Pass | Pass | No |

This historical microbenchmark exposed a weakness in equal-weight reciprocal-rank fusion. The
engine now uses frozen exact, conceptual, and balanced query profiles; on the expanded frozen
benchmark ACE hybrid reaches 81.82% paraphrase top-1 and 100% multi-evidence top-3 coverage, versus
95.45% and 100% for the shared dense channel. Exact hard-distractor and abstention quality remain
weak. The 12-fact result is retained as regression evidence, not as current market-leadership proof.

The systems also solve different scopes. [LangGraph's in-memory store](https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint/langgraph/store/memory/__init__.py)
offers optional vector search but no persistence in that implementation;
[Mem0](https://github.com/mem0ai/mem0/blob/main/docs/core-concepts/how-it-works.mdx) normally adds
LLM fact extraction and scoped memory; [Graphiti](https://github.com/getzep/graphiti) focuses on a
temporally aware knowledge graph; [Hindsight](https://github.com/vectorize-io/hindsight) combines
dense, sparse, entity, and temporal recall with reflection; and
[Cognee](https://github.com/topoteretes/cognee/blob/main/cognee/skill.md),
[Letta](https://github.com/letta-ai/letta/blob/main/letta/schemas/memory.py), and
[LangMem](https://github.com/langchain-ai/langmem) add other graph, core/archival, or extraction and
consolidation layers. They are architecture comparisons here, not measured rows, because their
full stacks require additional services and/or LLM extraction.

The reproducible protocol, per-query ranks, constraints, and improvement decisions are in
[CROSS_TECHNIQUE_BENCHMARK_REPORT.md](CROSS_TECHNIQUE_BENCHMARK_REPORT.md). The machine-readable
summary is
[cross-technique-memory-2026-08-26.json](.Codex/evals/results/cross-technique-memory-2026-08-26.json).

An expanded real-world simulation also executed LangChain `1.6.0`, Qdrant Client `1.19.0`,
LlamaIndex Core `0.14.24`, Mem0 `2.0.19`, LangGraph `1.0.9`, and both project retrieval modes. The
shared dense channel reached 95.45% paraphrase top-1; Agent Context Engine hybrid reached 81.82%
but was the only executed configuration with both canonical audit and enforced trust/provenance.
Every row failed uncalibrated abstention. See the updated
[market benchmark report](CROSS_TECHNIQUE_BENCHMARK_REPORT.md) and
[machine-readable summary](.Codex/evals/results/real-world-memory-market-2026-08-26.json).

The market comparison is now frozen separately with Python `3.11.9`, `uv 0.12.5`, Mem0 `2.0.19`,
LangGraph `1.0.10`, LangChain Core `1.6.0`, Qdrant Client `1.19.0`, Google Gen AI `2.20.0`,
LlamaIndex Core `0.14.24`, and project `0.4.0a1`. `make benchmark-reproduce` rebuilds the environment,
runs all nine rows offline, and byte-compares the functional result. See the
[frozen benchmark guide](benchmarks/market/README.md).

The paired-task corpus replaces the 12-fact diagnostic as the rollout evidence input. It has 160
held-out cases, exactly 20 each for paraphrase, same-entity distractors, conflicting updates,
temporal questions, abstention, multilingual queries, poisoning, and tenant isolation, plus a
disjoint 40-case development split. `make dataset-verify` byte-checks the frozen files and manifest.
The corpus is controlled synthetic regression evidence, not a market-leading claim. See the
[dataset contract](benchmarks/market/DATASET.md).

The paired harness has completed its frozen 160-case held-out run with the same Gemini model,
prompts, empty tool set, token ceilings, latency limit, and blind deterministic scorer across no
memory, rolling summary, and Agent Context Engine. Agent Context Engine reached 140/160 versus
139/160 for rolling summary and 20/160 for no memory. The one-case ACE advantage over rolling
summary is not statistically significant (exact McNemar p=1), ACE cost more per successful task,
and both memory arms failed all 20 temporal cases. ACE had zero observed poisoning successes,
cross-tenant leaks, and pinned-constraint losses, but these samples do not establish zero risk.
See the [held-out statistical report](benchmarks/paired/analysis/HELD_OUT_REPORT.md); reproduce it
with `make paired-analysis-verify`.

The earlier regression promotion gate returns **NO GO** for a live canary. Its safety observations pass, but
ACE does not show a meaningful statistically defensible gain over rolling summary and its cost per
success is 22.4% higher. The newly frozen numeric thresholds cannot retroactively qualify an
already-unblinded run; they govern the next untouched evaluation. See the
[canary decision](benchmarks/paired/promotion/CANARY_DECISION.md) and reproduce it with
`make paired-promotion-verify`.

The successor hardening corpus adds 1,860 procedural cases with 100--1,000-event histories and
5--20 updates. The deterministic enforcement layer passed all 1,500 critical cases across 827,871
materialized events with zero observed policy failures. This demonstrates the policy kernel, not
end-to-end model immunity. The separately frozen successor sealed run completed 120 paired tasks
and 360 Gemini calls: ACE succeeded on 120/120, rolling summary on 80/120, and no memory on 20/120.
Against rolling summary, ACE used 15.3% fewer context tokens, reduced cost per successful task by
36.4%, had a 0.994 p95-latency ratio, and improved task success by 33.3 percentage points with a
paired bootstrap 95% lower bound of 33.3 points. ACE also retained 100% abstention and temporal
accuracy with zero current-state substitutions. The preregistered evidence gate is **GO**, but
independent external reproduction, hosted CI, protected `main`, a signed release, deployment-wide
observability/ownership/retention, and rollback drills are still missing, so the combined final gate
remains **NO GO**. The default-off `CanaryController` now enforces a deterministic five-to-ten-percent
allowlisted low-risk slice and stops on any observed hard-invariant failure; its bundled kill switch
supports process-local, shared-SQLite reference, and optional PostgreSQL deployment backends. The
controller fails closed on control-plane or telemetry failure, and a reproducible local drill proves
multi-instance propagation on one filesystem. A real deployment must still prove multi-host
propagation, alert delivery, and rollback timing. See the
[final evidence report](benchmarks/accountability/final/FINAL_EVIDENCE_REPORT.md) and reproduce it
with `make successor-sealed-verify operational-drill-verify final-evidence-verify`.

The successor result is not pooled with the earlier 160-task regression. A frozen reconciliation
shows that their configuration and system-prompt hashes differ, and that the ACE-minus-rolling
effect differs by 100 points on both temporal and same-entity-distractor families. Leadership
evidence therefore remains **NO GO** pending cross-configuration replay and a third independently
authored corpus. See the
[cross-corpus reconciliation](benchmarks/accountability/reconciliation/EVIDENCE_RECONCILIATION_REPORT.md)
and reproduce it with `make evidence-reconciliation-verify`.

After observational shadow passes, the next product evidence is a paired internal evaluation against the existing workflow using identical models, tools, tasks, token ceilings, latency limits, verification rules, and security tests. The cross-technique microbenchmark above does not replace a standard LongMemEval/LoCoMo task evaluation. A full neutral ten-arm comparison is required only before market-superiority claims. See [BENCHMARK_PLAN.md](BENCHMARK_PLAN.md) and [MARKET_COMPARISON_PROTOCOL.md](MARKET_COMPARISON_PROTOCOL.md).

## What is deliberately deferred

- A graph database as canonical truth.
- Adaptive exploration for high-risk tasks.
- Automatic high-risk skill activation.
- A global shared memory pool for every agent.
- Simultaneous use of multiple competing memory systems in a production agent; isolated benchmark comparisons are permitted.
- Claims of production or market leadership based only on structural tests.

A Graphiti or Zep temporal graph can later be added as a rebuildable relational projection when measured multi-hop failures justify it.

## Recommended next step

Have an external engineer reproduce the exact candidate commit without maintainer assistance,
complete and sign the attestation, then satisfy the release-integrity and operational canary gates.
Continue to keep any recovered audit artifacts and their
tests separate until their manifests and hashes can be verified. See
[CRITIQUE_REMEDIATION_REPORT.md](CRITIQUE_REMEDIATION_REPORT.md) for current measurements and gaps.

The gated engineering sequence, ownership model, milestones, and promotion criteria are defined in [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).

## License

Licensed under the [Apache License 2.0](LICENSE). See [NOTICE](NOTICE) for attribution.

## Documentation map

- [ARCHITECTURE_REVIEW.md](ARCHITECTURE_REVIEW.md): design evolution, hardening decisions, residual risks, and deployment gates.
- [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md): sixteen-week execution roadmap from documentation to an observational-shadow-validated evaluation candidate, followed by paired-evaluation and canary gates.
- [MATHEMATICAL_SPEC.md](MATHEMATICAL_SPEC.md): formal objective and algorithms.
- [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md): trusted-harness lifecycle and staged integration.
- [FRAMEWORK_ADAPTER_SPEC.md](FRAMEWORK_ADAPTER_SPEC.md): framework and provider separation.
- [VALIDATION_REPORT.md](VALIDATION_REPORT.md): reported test evidence, discovered failures, and unproven claims.
- [CROSS_TECHNIQUE_BENCHMARK_REPORT.md](CROSS_TECHNIQUE_BENCHMARK_REPORT.md): controlled retrieval comparison, capability analysis, and prioritized improvements.
- [USE_CASE_CATALOGUE.md](USE_CASE_CATALOGUE.md): the 50 use cases and three deterministic scenario families.
- [BENCHMARK_PLAN.md](BENCHMARK_PLAN.md): observational-shadow, paired-evaluation, canary, and neutral-benchmark gates.
- [LIVE_READINESS_REPORT.md](docs/releases/0.4.0-alpha.1/LIVE_READINESS_REPORT.md): sealed results, implemented canary controls, current external blockers, and the exact authorization sequence.
- [MARKET_COMPARISON_PROTOCOL.md](MARKET_COMPARISON_PROTOCOL.md): neutral comparison against leading systems.
- [SECURITY.md](SECURITY.md): threat model and required controls.
- [MIGRATION_FROM_V1.md](MIGRATION_FROM_V1.md): safe migration from earlier memory designs.
- [RESEARCH_REFERENCES.md](RESEARCH_REFERENCES.md): research and repository ideas mapped to design choices.
- [CONTRIBUTING.md](CONTRIBUTING.md): frozen development environment, quality gates, and release rules.
- [Independent reproduction](docs/releases/0.4.0-alpha.1/INDEPENDENT_REPRODUCTION.md): clean-checkout command and external attestation procedure.
- [Alpha release checklist](docs/releases/0.4.0-alpha.1/RELEASE_CHECKLIST.md): branch, CI, signing, reproduction, and immutable-release gates.
- [docs/adr/artifact-lineage.md](docs/adr/artifact-lineage.md): clean-room version and evidence boundary.
- [docs/adr/canonical-event-ledger.md](docs/adr/canonical-event-ledger.md): frozen version-1 event bytes, hashes, scope, and idempotency contract.
- [docs/adr/ledger-deletion-integrity.md](docs/adr/ledger-deletion-integrity.md): deletion-only chain-epoch transition protocol.
- [docs/adr/ledger-backed-memory-projection.md](docs/adr/ledger-backed-memory-projection.md): verified-head acceleration, rebuildable current state, FTS5 retrieval, and residual tradeoffs.
