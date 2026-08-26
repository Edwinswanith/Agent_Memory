# Implementation Plan

Date: 2026-08-22
Last updated: 2026-08-25

## Objective

Build a reproducible, framework-neutral Agent Context Operating Layer, prove its safety and context quality in one real workflow, measure task impact in a sandboxed paired evaluation, and then confirm that result through a separately approved low-risk injection canary before investing in broad production infrastructure.

The 16-week target is an **observational-shadow-validated evaluation candidate**, not a live pilot or general-availability release. A sandboxed paired evaluation, low-risk injection canary, and general-availability decision follow only after their preceding gates pass.

## Current starting point

- The repository contains clean-room package `0.4.0.dev0` with a canonical ledger-backed local
  memory slice.
- Canonical event validation, deterministic serialization and hashing, SQLite append/idempotency,
  namespace and epoch isolation, same-process verified-head acceleration with external-writer
  invalidation, trusted identity/append context, deterministic correction and logical forgetting,
  incremental projection catch-up/quarantine, scoped FTS5 retrieval, optional Gemini/RRF retrieval,
  provenance, bounded untrusted context, a tool-calling adapter, verified replay, concurrency,
  rollback, interruption cleanup, and tamper detection are implemented.
- The current clean-room suite has 298 passing tests, one documented Python-version skip, and
  91.08% measured coverage. Ruff, format checking, strict mypy, and Bandit pass.
- The reproducible baseline uses Python 3.11+ and SQLite 3.37.0+, a checksum-pinned Linux `uv`
  bootstrap, a frozen `uv.lock`, and a locked dependency vulnerability audit. The workflow is
  configured to generate validation/artifact manifests and upload them with both distributions
  after a successful run. Hosted CI execution, retained artifacts, and signed publication
  provenance remain external promotion gates.
- First-slice resource bounds, stable redacted public errors, and one persisted active epoch per
  namespace are frozen in `docs/adr/canonical-event-ledger.md`.
- Structured valid-time/as-of state, ANN retrieval, semantic reranking, exact provider-token
  budgeting, deterministic 150-scenario replacement suite, and later engine layers are not yet
  implemented. The first live semantic benchmark reaches 75% paraphrase top-3 but only 41.67%
  top-1, so retrieval quality remains a blocking gate.
- The updated audit reports 48 package tests and 150 deterministic scenarios, but neither result is reproducible here yet.
- The `0.3.0` artifact label is ambiguous across the earlier and hardened audits.

The checkout is proceeding under the clean-room boundary recorded in `docs/adr/artifact-lineage.md`. Any recovered audited assets must still be verified by manifest and hash, and all new tests remain replacement evidence rather than reproduction of the missing audit suite.

## Assumptions

- Two full-time engineers at roughly 65–70% planned delivery capacity.
- One part-time product/evaluation owner.
- One milestone-based security reviewer.
- Python is the reference implementation language.
- SQLite and FTS5 are the deterministic development baseline.
- One custom Python harness is the first integration target.
- PostgreSQL work begins only after the G5 deterministic-core gate; ANN search and additional external framework adapters follow only after measured task value.

With one engineer, plan for approximately 22–26 weeks or reduce the target to a single-process internal prototype.

## Critical path

```text
Artifact decision and repository baseline
        |
        v
Canonical events, identity, and exact state
        |
        v
Execution, evidence, and skill projections
        |
        v
Hard-filtered retrieval and context optimization
        |
        v
Adapters, API, and deterministic evaluation suite
        |
        v
Production persistence and operational controls
        |
        v
Real-workflow observational shadow
        |
        v
Sandboxed paired evaluation and approved canary
```

Do not begin a downstream stage until its preceding gate passes.

## Recommended repository structure

```text
pyproject.toml
src/agent_context_engine/
  domain/              canonical events, identities, state, tasks, skills
  store/               repository interfaces and SQLite implementation
  projections/         state, execution, evidence, and skill projectors
  retrieval/           filters, channels, RRF, reranking, scoring, MMR
  context/             routing, typed pages, optimizer, packet assembly
  adapters/
    frameworks/        framework-neutral lifecycle adapter and integrations
    providers/         tokenizer, limits, caching, usage, and pricing profiles
  workers/             segmented projection and projection replay
  api/                 optional local FastAPI surface
  audit/               replay, chain, provenance, and consistency checks
  evaluation/          deterministic scenarios and paired benchmark runner
tests/
  unit/
  property/
  integration/
  security/
  scenarios/
docs/adr/
```

Keep this as a modular monolith. Separate services are not required for the MVP.

## Sixteen-week roadmap

| Timing | Milestone | Primary work | Owner | Exit gate |
|---|---|---|---|---|
| Week 1 | G0 — Reproducible baseline | Spend no more than three business days recovering the audited source, wheel, manifest, hashes, and fixtures; otherwise record a clean-room ADR; assign an unambiguous development version; create packaging, CI, linting, typing, test, and artifact-hash workflows | Both engineers | Clean install and build succeed; artifact lineage and the evidence boundary are documented; no reuse of ambiguous `0.3.0` without matching hashes |
| Weeks 2–3 | G1 — Canonical core | Implement event schema, canonical serialization, hash chain, idempotency, namespaces, actors, source types, repository interfaces, SQLite ledger, deterministic replay, and projection checkpoints | Engineer A | Replaying the same event stream creates byte-equivalent projection inputs; duplicates have one effect; event-chain and namespace tests pass |
| Weeks 3–4 | G2 — Authoritative state | Implement exact fact keys, schema-aware canonical values, valid and transaction time, temporal tombstones, authority policies, conflict quarantine, transition verification, and historical queries | Engineer A, reviewed by Engineer B | Current, historical, correction, late-arrival, absence, and conflict fixtures pass; similarity is never used to select current state |
| Weeks 4–6 | G3 — Execution and evidence | Implement task trees, active branches, revision, failed branches, separately validated checkpoints, immutable evidence, segment provenance, FTS5 lexical retrieval, pluggable embeddings, entity and temporal channels | Engineer B with storage support from A | Failed branches cannot enter any normal candidate corpus; every returned item has source provenance; checkpoints cannot self-validate |
| Weeks 6–7 | G4 — Retrieval safety and quality | Apply namespace, permission, branch, taint, and temporal eligibility before ranking; implement exact-identifier assertion-versus-mention handling, weighted RRF, bounded reranker interface, multiplicative quality scoring, type-conditioned decay, and MMR | Engineer B | Zero ineligible candidates reach ranking, caching, or context; identifier and branch regression fixtures pass |
| Weeks 8–9 | G5 — Context control | Implement deterministic query profiles, typed page fidelities, pinned-page residency, exact multiple-choice-knapsack selection with mandatory-category coverage, explicit `ContextBudgetError`, stable ordering, and decision logs | Engineer B | Optimizer matches brute force on bounded cases; required pages are never silently dropped; token budget compliance is 100%; solver bounds and timeout behavior pass contract tests |
| Weeks 8–9 | G6 — Skills and verified outcomes | Implement candidate, validated, active, quarantined, and retired skill states; unique verification keys; version retirement; risk tiers; manual activation by default; context-outcome records | Engineer A | Replayed outcomes are idempotent; one success cannot activate a skill; high-risk skills require independent approval |
| Weeks 10–12 | G7A — Persistence and isolation | After G5 passes, add PostgreSQL parity, versioned migrations, multi-process idempotency, row-level security, transactional outbox, and an idempotent projection worker | Engineer A with security review | SQLite/PostgreSQL contract parity passes; process-level contention preserves one valid chain; tenant access fails closed; queue retry and replay are deterministic |
| Weeks 10–11 | G7B — Adapter and API contracts | Implement framework-neutral lifecycle hooks, one custom Python harness, one provider profile, provider-aware token/cache/cost accounting, trusted tool receipts, and local-only FastAPI endpoints | Engineer B; Engineer A reviews only shared contracts | Adapter contract tests pass; model output cannot claim tool authority; package, wheel, clean install, and API smoke tests pass |
| Weeks 11–12 | G8 — Deterministic evaluation | Import original fixtures if recovered; otherwise convert the 50-use-case catalogue into a separately identified 150-fixture replacement suite; map every normative requirement to a test; add property, replay, optimizer, adapter, and adversarial suites; publish a validation manifest | Evaluation owner with Engineer B; Engineer A is limited to contract consultation | The complete pinned suite runs from a clean checkout; results, fixture IDs, environment, and hashes are reproducible; replacement evidence is not described as reproducing the missing audit |
| Weeks 13–14 | G9 — Privacy and operability | Add data classification and minimization, secret redaction, access audit, retention/deletion controls, encryption and credential handling, observability, replay/recovery tools, backup/restore, feature flags, kill switch, and rollback runbook | Engineer A and B with security and product review | Redaction and deletion-integrity assertions, backup-expiry checks, restore, queue-recovery, and rollback drills pass; the private allowlisted shadow environment and retention policy are approved |
| Weeks 15–16 | G10 — Observational shadow | Instrument one allowlisted workflow; define 20–50 high-value state keys; capture events and build context without injecting it into model prompts; adjudicate context packets and measure capture completeness, state accuracy, leakage, latency, cost, and abstentions | Engineer B plus product/evaluation owner | At least 100 representative task packets are reviewed; zero hard-invariant failures; pre-registered context-quality, latency, and cost thresholds pass; a written paired-evaluation proposal is approved |

Weeks overlap only where the dependency is an agreed interface with fixtures or mocks. Scenario and traceability-matrix authoring begins in Week 1, so G8 is suite completion rather than two weeks of new test design. In Week 11, Engineer B finishes G7B before shifting to G8; Engineer A remains on G7A except for bounded shared-contract reviews. Do not parallelize around unresolved event, identity, authority, or temporal semantics.

### Exact-optimizer execution contract

The MVP exact solver operates only inside declared bounds. Before solving, record pages, legal fidelities, mandatory-category count, token budget, and estimated state count. The initial default ceiling is two million dynamic-programming states, with a 250 ms wall-clock limit per context decision; tune these values only through a versioned provider or deployment profile. If an exact DP, ILP, or branch-and-bound solver cannot prove an optimum inside the limits, fail closed with `ContextBudgetError(reason="SOLVER_LIMIT")`. Do not silently bucket tokens, drop coverage constraints, or emit an approximate packet. Any later approximation must be separately named, logged, and evaluated.

## Workstream ownership

### Engineer A — Canonical data and operations

- Event ledger and repository contracts.
- State, skill, replay, and migration logic.
- SQLite and PostgreSQL implementations.
- API authentication boundary, row-level security, backups, and recovery.

### Engineer B — Context and integration

- Execution tree and retrieval pipeline.
- Typed pages and exact optimizer.
- Provider and framework adapters.
- Evaluation harness, shadow integration, and telemetry.

### Shared responsibilities

- Event and namespace contracts.
- Threat modeling and source-authority policy.
- Failure analysis and acceptance gates.
- Release manifest, documentation, and rollback rehearsal.

## First ten working days

1. Commit the documentation baseline and tag it as a design-only checkpoint.
2. Obtain the audited source archive, wheel, manifest, and hashes if they exist.
3. Decide explicitly between verified import and clean-room implementation.
4. Record the immutable chain scope and hard-deletion protocol in `docs/adr/ledger-deletion-integrity.md` before fixing the event schema.
5. Create `pyproject.toml`, the `src/` layout, test layout, and CI workflow.
6. Choose a new unambiguous development version and record artifact lineage.
7. Freeze the event envelope, canonical serialization, namespace format, source types, and idempotency rules.
8. Create a requirement-to-test traceability matrix, then write failing tests for append, duplicate delivery, chain verification, replay, source-type forgery, and cross-namespace access.
9. Implement the SQLite event ledger and one exact state key end to end, including a correction and historical query.
10. Demonstrate deterministic replay from an empty database and review G1 evidence.

## Test-first acceptance matrix

| Area | Minimum required evidence |
|---|---|
| Ledger | Duplicate, out-of-order, concurrent, corrupt, truncated, replayed, and restored event streams |
| State | Current, historical, transaction-time correction, late arrival, same-time conflict, quarantine, tombstone, and unknown |
| Execution | Grow, checkpoint, independent validation, revise, rollback, abandoned branch, and corpus-level failed-branch exclusion |
| Evidence | Namespace, permission, taint, branch, exact identifier, assertion-versus-mention, lexical/vector fusion, provenance, and diversity |
| Context | Pinned fidelity, mandatory coverage, impossible budget, exact versus brute-force optimizer, stable ordering, and cost accounting |
| Skills | Independent outcomes, replay idempotency, failure threshold, version retirement, preconditions, and high-risk approval |
| Adapters | Trusted identity, source derivation, tool proposal versus receipt, duplicate callbacks, provider usage parsing, and cache invalidation |
| Security | Cross-tenant access, prompt injection, source forgery, poisoned skill, stale cache, memory-derived authorization, deletion manifest, post-deletion chain epoch, and backup non-resurrection |

## Promotion gates

### Prototype gate

- Deterministic replay and projection equality.
- No unresolved P0/P1 invariant failures.
- Exact state and history work without embeddings.
- Every projection points to canonical events.

### Shadow gate

- All deterministic fixtures pass from a clean checkout.
- Namespace, permission, branch, and taint filters run before ranking.
- Failed-branch re-entry, unverified skill activation, pinned constraint loss, and memory-authorized action are zero in the test suite.
- Selected context has complete provenance and respects the declared budget.
- Context injection, skill auto-activation, and adaptive routing remain disabled.
- At least 100 representative task packets have an adjudicated quality record.

### Limited-pilot gate

- A sandboxed paired evaluation beats or matches the existing workflow on pre-registered real-task outcomes before live context injection begins.
- A separately approved low-risk context-injection canary then preserves that result without a safety regression.
- State and historical accuracy materially improve.
- Cost per successful task and p95 latency stay inside pre-registered limits.
- PostgreSQL parity, backup restore, audit replay, tenant isolation, and rollback drills pass.
- Manual skill activation and deterministic routing remain enabled; adaptive exploration remains off.

## Post-MVP release horizon

| Timing | Stage | Decision evidence |
|---|---|---|
| Weeks 17–18 | Sandboxed paired evaluation | Existing workflow versus deterministic context on the same held-out tasks, with context influence allowed only in the isolated evaluation; independent outcome verification and at least 100 paired task instances per arm for a rollout-driving result |
| Weeks 19–20 | Low-risk injection canary | Five to ten percent of an allowlisted traffic slice, instant kill switch, independent outcome verification, and paired comparison against the existing workflow |
| Weeks 21–24 | Sustained pilot | No hard-invariant failures, stable replay and recovery, acceptable cost and latency, and statistically or operationally meaningful task value |
| After Week 24 | General-availability review | Security sign-off, support and retention ownership, capacity evidence, incident drills, and an explicit go/no-go decision |

These dates are earliest credible review points, not release promises. Any hard-invariant failure returns the system to shadow mode.

## Now / Next / Later

### Now — Prove the deterministic core

- Repository and artifact baseline.
- Ledger, exact state, execution branches, evidence, and skills.
- Hard-filtered retrieval and exact context optimization.
- One custom harness and provider profile.
- Reproducible deterministic suite.

### Next — Prove real task value

- PostgreSQL parity and limited-tenant controls.
- One real workflow in shadow mode.
- Sandboxed paired internal evaluation before the approved low-risk injection canary.
- User-visible conflict, correction, and deletion operations.
- Limited low-risk context injection behind feature flags.

### Later — Scale only demonstrated value

- Additional framework and provider adapters.
- Production embeddings and calibrated cross-encoder.
- Temporal graph projection for measured multi-hop failures.
- Bounded adaptive routing trained on authoritative outcomes.
- Statistical skill activation for low-risk procedures.
- Full ten-arm neutral competitor benchmark before any market-superiority claim.

## Explicitly out of scope for the MVP

- A graph database as canonical truth.
- Autonomous high-risk skill activation.
- Adaptive exploration in production.
- Multi-region active-active deployment.
- Kafka or a microservice split.
- A shared global memory namespace for all agents.
- Supporting every framework and provider simultaneously.
- A large administration UI.
- Claims of market leadership based on test counts.

## Definition of implementation success

The implementation phase is successful when a clean checkout can:

1. Install and run the package without undocumented assets.
2. Replay canonical events into identical projections.
3. Answer current and historical state exactly.
4. Continue only the valid execution branch.
5. Retrieve authorized, attributable evidence without branch or tenant leakage.
6. Assemble a bounded context packet without losing mandatory pages.
7. Keep skill and controller learning dependent on independent verified outcomes.
8. Produce a reproducible validation manifest.
9. Pass shadow safety and quality gates, demonstrate better or equal real-task success in the sandboxed paired evaluation, and preserve it at acceptable cost in an approved injection canary.
10. Disable memory influence and recover safely through a tested rollback path.
