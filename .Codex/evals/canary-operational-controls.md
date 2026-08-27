# Eval: canary operational controls

## User journey

As an operator, I need every canary instance to stop safely when shared control state, telemetry,
safety invariants, task value, cost, or latency violates the release policy.

## Capability evals

- [x] Process-local switch is thread safe and first-writer-wins.
- [x] Shared-SQLite switch propagates across controller instances.
- [x] PostgreSQL switch is atomic across independent connections and isolates release scopes.
- [x] Every admission checks shared control state and fails closed when it is unavailable.
- [x] Telemetry excludes tenant IDs and memory content; telemetry failure stops admission.
- [x] Hard-invariant and value/economic failures activate the shared switch.
- [x] Executable operational drill verifies baseline fallback without claiming multi-host proof.
- [x] CI provisions PostgreSQL 16 and runs the real integration tests.

## Verification

- Focused canary, readiness, release, external-attestation, and operational-drill suites: 34 passed.
- Fresh local PostgreSQL 16 integration: 2 passed.
- Superseded package snapshot: 508 passed, 3 documented skips, 85.86% coverage. The production
  persistence phase adds separately recorded PostgreSQL memory-engine evidence.
- Ruff, strict mypy, Bandit, artifact reproduction, and diff checks: passed.

## Evidence boundary

The code and local drill pass. Production observability, an on-call owner, retention approval,
multi-host propagation, rollback timing, hosted CI, protected `main`, a signed release, and an
independent reproduction remain external gates. The machine canary decision remains `NO_GO`.
