# PostgreSQL memory persistence verification

Date: 2026-08-27

## Implemented boundary

- `PostgresEventLedger` is a deployment-shared canonical event ledger with namespace-scoped,
  serialized appends, idempotency, epoch enforcement, verified replay, checkpoint-to-head suffix
  verification, trusted-head reuse, and tamper detection.
- `PostgresMemoryEngine` uses that ledger with a distinct rebuildable SQLite projection per process.
- `MemoryEngine` and `EventLedger` protocols remove adapter dependence on either concrete backend.
- `migrations/postgres/0001_agent_context.sql` supports a separate migration owner;
  `initialize_schema=False` lets runtime roles operate without DDL authority.

## Executed evidence

- Fresh local PostgreSQL 16 UTF-8 cluster: 8/8 PostgreSQL integration tests passed.
- Covered two-engine sharing, concurrent same-tenant appends, projection loss/rebuild, structural tool
  adapter use, tenant isolation, checkpoint suffix reuse, canonical hash tampering, canary scope
  isolation, and first-writer-wins kill-switch activation.
- Existing SQLite, temporal-claim, and tool-adapter regression subset: 42/42 passed.
- Full package suite without `ACE_TEST_POSTGRES_DSN`: 512 passed, 9 documented skips; overall
  coverage 81.18%. Eight skips are PostgreSQL tests that hosted CI is configured to execute.
- A migration-owner/runtime-role drill passed with no runtime DDL, `UPDATE`, or `DELETE` authority
  on canonical events or active epochs; the mutable head and kill-switch tables alone allow update.
- Ruff, formatting, strict mypy, Bandit, and reproduction/evidence verifiers are required again at
  the phase commit gate.

## Evidence boundary

This establishes a real shared persistence implementation and local PostgreSQL behavior. It does
not establish managed-database availability, backup restore time, point-in-time recovery, external
hash anchoring, pool sizing, deployment latency, or multi-region failover. Those remain deployment
and canary gates; the final decision remains `NO_GO` until their external evidence exists.
