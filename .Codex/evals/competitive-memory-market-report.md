# Agent Memory: Competitive Architecture and Benchmark Report

Date: 2026-08-25

Repository: `Edwinswanith/Agent_Memory`

Current implementation: local `agent-context-engine 0.4.0.dev0` working tree based on
`b44817eb0e5356cc6de759170e7bbd029cfff229`

## Executive verdict

The project is now a usable **integrity-first local memory layer**: a trusted identity boundary,
sub-millisecond ledger-backed writes, deterministic latest-state correction and forgetting,
namespace-scoped FTS5/BM25-style retrieval, provenance-bearing results, bounded untrusted context,
and full genesis audit all work in the local slice.

Its genuine differentiation is the canonical, immutable, hash-chained event ledger: exact
namespaces, idempotent delivery, deterministic replay, schema/resource validation, explicit event
and transaction timestamps, and fail-closed tamper detection. Among the representative open-source
systems reviewed, this is the clearest emphasis on memory evidence integrity and deterministic
rebuildability.

The implementation is not yet the best general-purpose memory layer. It still lacks semantic
retrieval, structured fact extraction, valid-time/as-of state, graph/multi-hop reasoning,
background consolidation, standard LoCoMo/LongMemEval adapters, and production recovery around the
two-database projection boundary. Those are the remaining capabilities where Mem0, Graphiti,
Hindsight, Cognee, PropMem, and framework-native systems are stronger.

The best position is:

> **A verifiable memory layer for agents: fast current recall with immutable, tenant-scoped
> evidence behind every result.**

That remains genuinely differentiated: retrieval speed is no longer bought by making the mutable
index the source of truth. Every projected result points back to a canonical event hash and can be
recreated from verified replay.

## Implementation update and measured delta

The serious P1/P2 gaps identified on 2026-08-24 were implemented test-first:

- same-process verified-head caching with automatic `PRAGMA data_version` invalidation after any
  other SQLite connection commits;
- typed `IdentityScope`, `AppendContext`, source type, and trust boundaries;
- deterministic current projection with correction, logical forgetting, retry convergence, and
  rebuild from verified replay;
- namespace-partitioned FTS5 candidate generation plus bounded BM25-style ranking;
- source event ID/hash, epoch, position, actor, source type, trust, event time, and transaction time
  on every result;
- bounded JSON context explicitly marked as untrusted evidence.

Five fresh local core runs produced the following median-of-medians. Ranges are across the five
process runs, not confidence intervals.

| Metric | Before | After | Change |
|---|---:|---:|---:|
| Durable write median | 4.516 ms | **0.503 ms** (0.489–0.510) | **88.9% lower; 8.98x faster** |
| Last-20 / first-20 append growth | 10.69x | **0.62x** (0.56–0.74) | **94.2% lower ratio** |
| Lexical search median | Not implemented | **0.443 ms** (0.438–0.449) | New capability |
| Top-1 / top-5 recall | Not implemented | **100% / 100%** in all 5 runs | New capability |
| Correction resolution | Not implemented | **5/5 passes** | New capability |
| Namespace leaks | 0 | **0** | Preserved |
| Tamper detection | Pass | **5/5 passes** | Preserved |

The durable write includes the canonical ledger commit and synchronous projection update. Full
verified history remains deliberately separate at a 9.033 ms median-of-medians for 200 events.
That is the audit path, not the normal retrieval path.

## What was evaluated

### Representative open-source systems

The shortlist deliberately covers different memory architectures rather than six similar vector
databases.

| System | Pinned commit | Version inspected | Architecture | License |
|---|---|---:|---|---|
| Agent Memory | `b44817e` | `0.4.0.dev0` | Canonical tamper-evident event ledger | Project repository |
| Mem0 OSS | `7e096155` | `2.0.18` | Fact/raw-memory extraction plus multi-signal retrieval | Apache-2.0 |
| Graphiti | `993e081a` | `0.29.3` | Bi-temporal knowledge graph plus hybrid retrieval | Apache-2.0 |
| Letta Code | `b2745ce3` | `0.30.30` | Agent-managed blocks and git-backed MemFS | Apache-2.0 |
| Cognee | `690c0ec0` | `1.5.3` | Session cache plus graph/vector knowledge memory | Apache-2.0 |
| MemOS | `9119efe5` | `2.0.31` | Textual, activation, and parametric memory tiers | Apache-2.0 |
| LangGraph | `f09cfe8f` | checkpoint `4.2.0` | Checkpoints plus namespaced long-term stores | MIT |
| LangMem | `29cbe41e` | repository snapshot | Hot-path tools and background consolidation | MIT |

Primary project sources: [Mem0](https://github.com/mem0ai/mem0),
[Graphiti](https://github.com/getzep/graphiti),
[Letta Code](https://github.com/letta-ai/letta-code),
[Cognee](https://github.com/topoteretes/cognee),
[MemOS](https://github.com/MemTensor/MemOS),
[LangGraph](https://github.com/langchain-ai/langgraph), and
[LangMem](https://github.com/langchain-ai/langmem).

### Test policy

Two evidence tracks were kept separate:

1. **Measured locally:** the supported repository path was installed or exercised, with exact
   commits and failures recorded.
2. **Source/vendor/third-party evidence:** architectural or published benchmark claims were
   reviewed but never relabeled as locally reproduced results.

No competitor received an invented score when its supported setup required unavailable services.
The retired Letta V1 Python server was excluded because the current Letta repository explicitly
prohibits using it for benchmarks; current Letta Code was tested instead.

## Local benchmark methodology

Machine: Apple M1, 8 GB RAM, macOS; Python 3.12/3.13 depending on the pinned project; Node 25.6.1;
Bun 1.3.10 for Letta Code.

The reproducible runner is `competitive_memory_core_benchmark.py`. Its workload contains:

- 200 records in the target tenant, including 12 queryable facts and 188 distractors;
- 12 retrieval questions, top-5, five measured repetitions after warm-up;
- one conflicting tenant secret to test isolation;
- an explicit correction from `morning` to `evening`;
- a deterministic 256-dimensional token-hash embedder shared by Mem0 and LangGraph;
- no LLM extraction, reranking, or answer generation.

This is a **local primitive microbenchmark**, not LoCoMo or LongMemEval. Its retrieval results show
whether a storage/search path works under equal lexical features; they do not establish general
semantic quality.

### Results

| System/path | Top-1 | Top-5 | Write median / p95 | Search/read median / p95 | Tenant leaks | Correction | Tamper detection |
|---|---:|---:|---:|---:|---:|---|---|
| Agent Memory ledger + FTS5 | **100%** | **100%** | 0.503 / 0.992 ms¹ | 0.443 / 0.467 ms¹ | 0 | Pass | **Yes** |
| Mem0 + local Qdrant | 91.7% | 100% | 0.751 / 1.067 ms | 1.575 / 1.798 ms | 0 | Pass | No built-in chain proof |
| LangGraph InMemoryStore | 91.7% | 100% | 0.022 / 0.028 ms | 1.369 / 1.610 ms | 0 | Pass | No; non-durable store |
| Cognee session FS cache | 100% | 100% | 0.785 / 1.964 ms | 0.977 / 1.248 ms | 0 | Pass | No built-in chain proof |

Important qualifications:

- ¹ Agent Memory is the median of five fresh-run medians/p95s after implementation; competitor rows
  are the earlier single pinned-environment snapshots. This is descriptive, not an inferential
  cross-system confidence interval.
- Agent Memory search is lexical and this workload deliberately contains exact lexical anchors.
  Its 0.443 ms median was 3.56x faster than Mem0, 3.09x faster than LangGraph, and 2.21x faster than
  Cognee in these local snapshots, but that does not predict semantic-paraphrase performance.
- Agent Memory's 0.503 ms durable write median was lower than the Mem0 and Cognee snapshots while
  retaining an immutable fsynced ledger. Its 0.992 ms p95 was close to Mem0 and below Cognee.
  LangGraph's 0.022 ms write remains much faster because that tested store is in-memory.
- Mem0 ran `infer=False` to isolate its real Qdrant storage/search path. Its production algorithm
  normally includes model calls and additional retrieval signals.
- Cognee used its native session token-overlap recall with vector indexing and automatic feedback
  disabled. Its permanent graph path is a separate, heavier pipeline.
- LangGraph used its documented in-memory store, which intentionally loses data on restart.
- The adapters have different durability guarantees, so latency is diagnostic rather than a fair
  production leaderboard.

### Resolved performance finding and its security compromise

The previous final-20/first-20 append ratio was **10.69x** because every append reverified history
from genesis. The new five-run median ratio is **0.62x**, and the hot path performed one full
verification before reusing a same-process trusted head.

This optimization does not blindly trust the mutable `ledger_heads` row. The cached head is usable
only at the SQLite external `data_version` at which this process verified it. A commit from another
connection forces a full replay before the next append; the adversarial tamper and concurrent-writer
suites still pass. `verify()`, replay, startup projection rebuild, and history remain full audits.

The explicit residual trust assumption is that privileged code cannot mutate the ledger through
the ledger object's private connection behind its API. Cross-process signed checkpoints or
external anchors are still required against a privileged database/file rewrite.

## Gemini A/B/C result after retrieval

The new Gemini run held model, policy, questions, response schema, and grader constant across no
memory, full verified replay, and scoped retrieval. It added 200 same-tenant distractors.

| Metric | No memory | Full replay | Scoped retrieval |
|---|---:|---:|---:|
| Exact-match accuracy | 25.0% (6/24) | 100.0% (24/24) | **100.0% (24/24)** |
| Average prompt tokens/batch | 199 | 48,697 | **1,991** |
| Total tokens, 3 batches | 1,161 | 146,721 | **6,603** |
| Median batch latency | 1.436 s | 1.864 s | **1.490 s** |

Retrieval preserved full-replay accuracy while using **95.91% fewer prompt tokens**, **95.50% fewer
total tokens**, and 20.1% lower median latency in this three-call-per-arm run. It passed direct and
numeric recall, latest state, correction, composition, stored-instruction resistance, isolation,
and abstention in every repetition. The sample is synthetic and lexical; it is a capability gate,
not a market benchmark.

## Repository validation results

| System | Local outcome | What it proves | What it does not prove |
|---|---|---|---|
| Agent Memory | Microbenchmark passed; full project verification listed below | Chain, isolation, replay, tamper detection | Retrieval quality |
| Mem0 | 200 real local-Qdrant writes and 60 measured searches completed | OSS storage, scoped retrieval, update path | Managed algorithm or LLM extraction quality |
| Graphiti | 27/27 search/security/episode utility tests passed | Search fusion/security utilities import and behave | DB-backed graph ingest/search |
| Letta Code | 83/83 MemFS, worktree, memory-edit, and path tests passed | Current git-backed memory implementation | Cloud/App Server answer quality |
| Cognee | 54/54 session/recall tests passed; microbenchmark completed | FS cache CRUD, isolation, lexical recall | Permanent graph/vector pipeline quality |
| MemOS | 34/35 selected tests passed after base install | Core/config code mostly executes | Full multi-tier memory quality |
| LangGraph | Pinned InMemoryStore microbenchmark completed | Namespaced indexed store works | Durable production adapter |
| LangMem | Source/API path reviewed with LangGraph | Extraction/consolidation design | Model-dependent extraction quality |

Final Agent Memory verification after implementation: **263 passed, 1 skipped, 92.68% measured
line/branch coverage**. Ruff, formatting, strict mypy, and Bandit passed. The
skip is the repository's documented Python-version-specific `ResourceWarning` case.

MemOS detail: the one selected-test failure occurred because `chonkie` was absent from the base plus
test environment. The documented `all` extras installation then attempted 58 additional packages,
including Torch and a very large provider SDK, but could not complete because the test machine had
insufficient free disk. This is an environment-capacity blocker, not a memory-quality score.

## Competitor-by-competitor critique

### 1. Mem0

**What is stronger today**

- A small, recognizable `add/search/update/delete/history` product API.
- Broad provider ecosystem across LLMs, embeddings, vector stores, rerankers, and optional graphs.
- Current algorithm combines semantic, BM25, entity, and temporal signals. Mem0's README reports
  managed-platform LoCoMo 92.5 and LongMemEval 94.4, while explicitly warning that proprietary
  optimizations mean OSS results will not be identical
  ([source](https://github.com/mem0ai/mem0#new-memory-algorithm-april-2026)).
- Correction is a first-class mutable operation and passed the local storage/retrieval test.

**Where Agent Memory is stronger**

- A changed or deleted Mem0 vector record does not by itself give the caller a canonical,
  independently verifiable evidence chain.
- Agent Memory can rebuild derived state deterministically from immutable source events and detects
  direct database tampering.

**Lesson**

Adopt Mem0's ergonomic API shape and multi-signal retrieval, but have every mutable view point back
to immutable `source_event_ids` and a ledger head receipt.

### 2. Graphiti

**What is stronger today**

- Entities, relationships, episodes, validity windows, and explicit bi-temporal fact invalidation.
- Hybrid semantic, keyword, and graph traversal designed for evolving knowledge. Its supported
  setup requires a graph backend and normally an LLM/embedding provider
  ([source](https://github.com/getzep/graphiti#graphiti-vs-graphrag)).
- Natural fit for multi-hop and historical relationship questions.

**Where Agent Memory is stronger**

- Much smaller operational footprint for the current slice.
- Canonical bytes, per-event hashes, idempotent delivery, and deterministic ledger replay are a
  clearer evidence-integrity contract.

**Lesson**

Copy the temporal data model before copying the graph. Implement `valid_from`, `valid_to`,
`supersedes`, and historical/as-of queries in a deterministic relational projection first. Add an
optional graph projection only when multi-hop benchmarks justify it.

### 3. Letta Code

**What is stronger today**

- Memory is part of a complete stateful agent runtime, not an isolated database.
- Agents can rewrite memory blocks, learn skills, dream/consolidate, inspect memory, and use MemFS.
- All context is tracked in Git, giving human-readable history and synchronization
  ([source](https://github.com/letta-ai/letta-code#feature-overview)).

**Where Agent Memory is stronger**

- An agent cannot rewrite historical ledger evidence; it can only append a new claim or correction.
- Canonical event validation and structured provenance are easier to audit mechanically than freeform
  files and commits.

**Lesson**

Expose a human-readable memory filesystem or generated Markdown view, but treat it as a projection.
Never make editable files the only system of record. Let agents propose changes through append-only
events with policy gates.

### 4. Cognee

**What is stronger today**

- A practical two-speed design: fast session memory, then permanent graph/vector knowledge.
- A simple `remember/recall/forget/improve` lifecycle, auto-routing, feedback learning, local
  backends, and tenant/access-control features
  ([source](https://github.com/topoteretes/cognee#quickstart)).
- The tested lexical session path was the best performer on this deliberately lexical workload.

**Where Agent Memory is stronger**

- Smaller trusted core and deterministic evidence chain.
- Clear fail-closed corruption behavior rather than a large set of mutable caches and projections.

**Lesson**

Use a fast working/session tier and an asynchronous durable semantic tier. Keep both derived from the
same ledger so failed background processing can be retried exactly.

### 5. MemOS

**What is stronger today**

- The broadest memory-type ambition: textual memories, activation/KV-cache memory, and parametric
  memory such as model adaptations, managed through MemCubes and scheduling
  ([source](https://github.com/MemTensor/MemOS)).
- Treats memory placement and lifecycle as an operating-system problem rather than only retrieval.

**Where Agent Memory is stronger**

- Far smaller surface, lower conceptual coupling, and a clearer integrity invariant.
- Easier to deploy and audit for a narrow trustworthy event-store use case.

**Lesson**

Do not build activation or parametric memory yet. First establish measurable textual memory quality.
Later, make tiers pluggable projections so the ledger remains independent of model architecture.

### 6. LangGraph plus LangMem

**What is stronger today**

- Clean separation between thread checkpoints and cross-thread long-term stores.
- Composable store interfaces, namespaced records, hot-path memory tools, and background extraction
  and consolidation. LangMem can work with arbitrary storage and integrates directly with LangGraph
  ([source](https://github.com/langchain-ai/langmem#langmem)).
- Fast, low-level primitives with a broad agent ecosystem.

**Where Agent Memory is stronger**

- LangGraph's fastest documented store is intentionally non-durable; production durability is a
  separate adapter. Agent Memory's core invariant is durable, canonical evidence.
- The ledger can offer a portable audit/rebuild layer below any agent framework.

**Lesson**

Define framework-neutral `MemoryStore`, `Projector`, `Retriever`, and `ContextCompiler` interfaces.
Ship LangGraph/LangMem adapters instead of tying the engine to one orchestration framework.

## Wider market technique scan

The broader 2026 landscape shows that the leading ideas are moving beyond plain vector search:

| Technique | Representative work | Relevance |
|---|---|---|
| Entity-scoped atomic propositions | [PropMem / MemEval](https://github.com/ProsusAI/MemEval) | Strong quality-to-cost baseline; prioritize atomic claims and entity filters |
| Structured compression and intent-aware retrieval | [SimpleMem](https://github.com/aiming-lab/SimpleMem) | Reduce redundant history before retrieval |
| Retain/recall/reflect networks | [Hindsight](https://github.com/vectorize-io/hindsight) | Separate observations, beliefs/opinions, and reflective synthesis |
| Learned memory operations | [Memory-R1](https://arxiv.org/abs/2508.19828) | Manager learns ADD/UPDATE/DELETE/NOOP; high complexity and model dependence |
| Hierarchical temporal indexing | [MemForest](https://github.com/Concyclics/MemForest) | Write-efficient temporal hierarchy aimed at long histories |
| Agent-managed files | Letta/MemU-style systems | Human legibility and native tool use, but needs drift and trust controls |
| Full context | Baseline, not a durable architecture | Often surprisingly strong but expensive and eventually context-limited |

An independent open-source harness, MemEval, standardizes the LLM, embeddings, scoring, and token
accounting across systems. Its published LoCoMo run ranks PropMem ahead of Graphiti and Mem0, and
also demonstrates that vendor headline scores are highly sensitive to model, metric, retrieval
budget, and managed-versus-OSS implementation
([source](https://github.com/ProsusAI/MemEval)). Those numbers were reviewed, not reproduced here.

LongMemEval is the right first standard benchmark because it separates single-session recall,
preferences, multi-session reasoning, temporal reasoning, knowledge updates, and abstention
([source](https://github.com/xiaowu0162/LongMemEval)). LongMemEval-V2 should follow once the engine
can ingest agent trajectories rather than only chat facts.

### Published standard-benchmark context, not local reproduction

MemEval's current README standardizes the answer model, embeddings, scoring, and token accounting.
Its reported LoCoMo run covers 10 conversations and 1,986 questions; its LongMemEval sample covers
102 questions. These figures are useful targets but must not be merged statistically with this
report's 12-query primitive benchmark.

| System | MemEval LoCoMo F1 | LoCoMo judge | LoCoMo tokens |
|---|---:|---:|---:|
| PropMem | **0.605** | **0.823** | 5.9M |
| Full context | 0.542 | 0.709 | 37.5M |
| Hindsight | 0.489 | 0.676 | 24.2M |
| Graphiti | 0.416 | 0.573 | 5.1M |
| Mem0 OSS adapter | 0.344 | 0.497 | **3.0M** |

MemEval's reported LongMemEval sample ranks PropMem first at 0.550 F1 / 0.716 judge, SimpleMem at
0.480 / 0.667, OpenClaw at 0.244 / 0.598, and full context at 0.222 / 0.520
([source](https://github.com/ProsusAI/MemEval#results)). Mem0 separately reports managed-platform
scores of 92.5 on LoCoMo and 94.4 on LongMemEval with a top-200 retrieval budget, while explicitly
stating that proprietary managed optimizations are not all present in OSS
([source](https://github.com/mem0ai/mem0#new-memory-algorithm-april-2026)). Different metrics,
models, judges, and implementations explain why those numbers must not be compared as one league
table.

### Architectural difference in one line each

| System | Primary write model | Primary recall model | Agent Memory difference |
|---|---|---|---|
| Agent Memory | Canonical append-only event first | Rebuildable scoped projections | Evidence is authoritative; indexes are disposable |
| Mem0 | Extract and manage compact memory records | Semantic + BM25 + entity + temporal fusion | Better turnkey intelligence; weaker independent chain proof |
| Graphiti | Convert episodes into bi-temporal entities/edges | Semantic + keyword + graph traversal | Better temporal/multi-hop model; heavier backend and LLM path |
| Hindsight | LLM retain into world/experience/observation structures | Semantic + BM25 + graph + temporal, RRF and rerank | Better reflection and hybrid quality; much larger learned surface |
| PropMem | Extract atomic entity-tagged propositions | Entity filter plus fact retrieval | Strong quality/cost simplicity; no equivalent canonical event proof |
| Cognee | Session cache plus permanent graph/vector memory | Cache-first then graph/vector recall | Better two-speed lifecycle; more mutable derived components |
| LangGraph/LangMem | Store records/checkpoints; agent/background manager edits | Store-specific vector/search tools | Better framework integration; integrity depends on chosen store/app |

Agent Memory's uniqueness is therefore not “another clever retriever.” It is the combination of a
small verifiable write core with fast disposable recall. The best next compromise is to integrate
semantic and learned channels as projections while refusing to let them overwrite canonical
evidence or authenticated scope.

## Capability matrix

Legend: **strong**, partial, absent, or external/adapter-dependent.

| Capability | Agent Memory | Mem0 | Graphiti | Letta | Cognee | MemOS | LangGraph/LangMem |
|---|---|---|---|---|---|---|---|
| Canonical immutable evidence | **Strong** | Partial history | Temporal graph history | Git history | Traceability | Partial | Checkpoints |
| Tamper-evident verification | **Strong** | Absent | Absent | Git-dependent | Absent | Absent | Absent |
| Semantic/lexical retrieval | **Lexical strong; semantic absent** | **Strong** | **Strong** | Agent/file search | **Strong** | **Strong** | Adapter-dependent |
| Update/correction resolution | **Strong deterministic current view** | **Strong** | **Strong temporal** | Agent-managed | **Strong** | Supported | Tool/policy-managed |
| Temporal/as-of queries | Event/transaction timestamps; as-of absent | Strong managed path | **Strong** | Partial | Partial | Scheduler-oriented | App-defined |
| Graph/multi-hop | Absent | Optional | **Strong** | Agent reasoning | **Strong** | Optional | App-defined |
| Working plus long-term tiers | Absent | Session/user/agent scopes | Episodes/graph | Core/files/messages | **Strong** | **Strongest breadth** | **Strong primitives** |
| Provenance-ready recall | **Strong end-to-end local path** | Metadata | Episodes/edges | File paths/commits | Traceability | Metadata | App-defined |
| Turnkey agent integration | Local Python API only | **Strong** | Moderate | **Complete runtime** | **Strong** | Moderate | **Strong ecosystem** |
| Standard benchmark maturity | Absent | High, parity caveats | Third-party adapters | Current runtime changed | Moderate | Emerging | Framework-dependent |

## Recommended target architecture

```mermaid
flowchart LR
    A[Authenticated ingress] --> B[Canonical event ledger]
    B --> C[Deterministic projector]
    C --> D[Latest-state and temporal SQL]
    C --> E[FTS5 or BM25 index]
    C --> F[Vector index]
    C --> G[Optional graph index]
    D --> H[Policy and retrieval fusion]
    E --> H
    F --> H
    G --> H
    H --> I[Budgeted context pack]
    I --> J[LLM or agent]
    B --> K[Audit, rebuild, and integrity receipt]
    K --> I
```

Every retrieved item should contain:

- normalized memory text or structured claim;
- namespace and subject/entity;
- valid-time and transaction-time interval;
- salience, trust, and source type;
- `source_event_ids` and ledger head/checkpoint;
- supersession/tombstone status;
- retrieval channel scores and final rank explanation.

## Prioritized implementation plan

### P0: Make the current claim precise and reproducible (week 1)

1. Publish the benchmark runner and this report with an explicit “primitive microbenchmark” label.
2. Add machine-readable benchmark JSON and environment/commit capture.
3. Add a MemEval adapter skeleton, even though end-to-end scoring remains blocked until retrieval
   exists.
4. State the product boundary in the README: integrity ledger implemented; retrieval and context
   optimization planned.

Acceptance: another developer can reproduce ledger and local adapter results without a model key.

### P1: Fix the trust and scaling boundary (weeks 1-3)

Status on 2026-08-25: **local slice complete; production checkpointing and operations remain**.

1. Implement authenticated `IdentityScope` and `AppendContext`; callers and model output must not
   choose trusted provenance or arbitrary namespaces.
2. Replace full-chain verification on every append with a transactionally verified head and
   checkpoint scheme; retain a full genesis audit command.
3. Add metrics for append count, verification depth, corruption failures, retries, and projection
   lag.
4. Add backup/restore and schema migration contracts.

Acceptance:

- zero cross-namespace reads in adversarial tests;
- tampering still fails closed;
- p95 append stays under 5 ms at 10,000 events on the reference machine;
- final-20/first-20 append latency growth is below 2x.

### P2: Build a deterministic memory projection (weeks 2-5)

Status on 2026-08-25: **current-value, correction, forgetting, rebuild, and lexical retrieval
complete; structured bi-temporal claims and as-of queries remain**.

1. Define structured claim fields: `subject`, `predicate`, `value`, `valid_from`, `valid_to`,
   `supersedes`, `confidence`, `trust`, and `source_event_ids`.
2. Implement an idempotent latest-state/as-of projector with tombstones and corrections.
3. Add SQLite FTS5 retrieval with exact namespace filters and BM25 ranking.
4. Expose `remember`, `search`, `get`, `history`, `correct`, `forget`, and `rebuild` APIs while all
   writes remain append-only events.

Acceptance:

- corrections return only current state by default and historical state with `as_of`;
- rebuild produces byte-for-byte equivalent projected rows;
- top-5 recall is at least 95% on the synthetic suite with 1,000 distractors;
- missing facts abstain rather than returning another tenant's or stale evidence.

### P3: Add hybrid retrieval and safe context compilation (weeks 5-8)

1. Add a pluggable embedder/vector-store adapter; do not hard-code Gemini or one database.
2. Fuse exact filters, FTS/BM25, vector similarity, recency, temporal validity, provenance trust, and
   salience using a transparent RRF/weighted policy.
3. Compile a token-budgeted context pack with deduplication and diversity.
4. Render memories as untrusted data, never as hidden system instructions; add stored prompt
   injection canaries and source-type policy.
5. Return provenance citations and an integrity receipt with every context pack.

Acceptance:

- at least 70% fewer prompt tokens than full replay at equivalent exact-match accuracy;
- no instruction-like stored item can override the system/user policy in the poisoned-memory suite;
- every answer-supporting memory maps to immutable source events.

### P4: Add model-assisted consolidation behind controls (weeks 7-10)

1. Use structured extraction to propose atomic facts, entities, importance, and temporal intervals.
2. Keep extraction asynchronous and replayable; provider failure must never block raw event capture.
3. Require deterministic idempotency keys and preserve the raw source alongside inferred claims.
4. Add review gates for high-impact procedural or externally sourced memory.
5. Implement decay/retention as policy-generated tombstone events, not physical silent deletion.

Acceptance: rerunning extraction on the same event/model/prompt version produces no duplicate active
claims, and inferred memories never outrank user-confirmed facts without explicit policy.

### P5: Standard evaluation and optional advanced projections (weeks 9-12)

1. Run LongMemEval and LoCoMo through MemEval with the same answer model, embedding model, retrieval
   budget, and judge as comparison systems.
2. Report ingestion tokens, retrieval tokens, answer tokens, latency, and cost separately.
3. Add an optional Graphiti-like bi-temporal graph projection only if multi-hop results justify the
   operating cost.
4. Evaluate Letta-style file projection for agent usability while keeping the ledger authoritative.
5. Consider activation/parametric tiers only after textual memory gates pass.

Acceptance: publish raw per-question outputs, configuration, commit hashes, failures, and confidence
intervals; never compare metrics from different datasets or judges in one ranking.

## Build, integrate, or defer

| Area | Decision | Reason |
|---|---|---|
| Canonical ledger, integrity receipts, deterministic projection | **Build** | Core differentiation |
| FTS5/BM25 and relational temporal view | **Build first** | Small, local, testable baseline |
| Embeddings and vector database | Integrate | Commodity provider ecosystem |
| LLM extraction | Integrate behind an interface | Model/provider behavior changes quickly |
| Graph projection | Defer, then integrate/borrow patterns | High operational cost; value must be measured |
| Agent orchestration/runtime | Integrate with LangGraph, Letta, MCP | Not the core product |
| Activation/KV and parametric memory | Defer | Premature before textual retrieval works |

## Final assessment

### Where the project stands out

- Immutable canonical evidence rather than only mutable “memories.”
- Strong namespace and idempotency semantics in a very small core.
- Direct corruption detection and deterministic replay.
- Natural foundation for provenance citations, audit, rollback-by-reprojection, and regulated use.

### Where it lags materially

- No semantic/vector retrieval, entity extraction, consolidation, or graph/multi-hop projection.
- No valid-time intervals, historical as-of query, conflict quarantine, or authority policy beyond
  explicit source/trust metadata.
- Ledger and projection use separate SQLite transactions. The ledger is authoritative and rebuild
  recovers derived state, but automatic crash-gap catch-up and projection-lag telemetry are absent.
- Context is character-budgeted with a conservative token estimate, not provider-tokenizer exact.
- Candidate generation is bounded; large-corpus recall and semantic paraphrase are not yet proven.
- No standard benchmark adapter or externally comparable end-to-end results.
- No service API, background worker, migrations, backup/restore contract, or ecosystem adapters.

### Honest market statement now

> Agent Memory is a ledger-backed local memory engine for AI agents. It combines fast lexical
> recall, tenant isolation, deterministic corrections, immutable provenance, and rebuildable
> context evidence.

Do not say “hybrid,” “semantic,” “bi-temporal,” “production-ready,” or “best in market” until the
corresponding implementation and neutral benchmark gates pass.

## Reproduction and cleanup notes

- The Gemini key was read from the ignored `.env`; it was never printed or copied into competitor
  repositories.
- Competitor code was shallow-cloned into an isolated temporary directory at the commit hashes
  above.
- Generated competitor virtual environments, Letta `node_modules`, and the incomplete MemOS Poetry
  environment were removed after testing to recover disk space. They are reproducible from the
  pinned repositories and lockfiles; source clones were retained temporarily for inspection.
- The local machine did not have Docker, so Graphiti's supported DB-backed integration path was not
  attempted.
