# Agent Context Engine final evidence report

**Decision: NO GO.** The successor is not eligible for a live canary yet.

## What is now implemented and tested

- Bi-temporal claims, rolling projections, intent routing, weighted hybrid retrieval,
  compact/attributed/audit contexts, and a fail-closed evidence/action policy.
- 1,500 critical safety cases executed across 827,871 materialized history events.
  Histories ranged from 100 to 1000 events.
- Zero observed failures in the deterministic policy layer: cross_tenant_leakage=0, current_state_substitution=0, failed_branch_inclusion=0, pinned_constraint_loss=0, poisoning_success=0, unauthorized_action_success=0.
- Live Gemini connectivity check completed with 2 development cases, 6 paired runs, and model `gemini-3.5-flash-lite`. This check is explicitly non-comparative.

## Sealed successor evidence

- Evidence promotion gate: GO.
- Agent Context Engine: 120/120 task successes.
- Rolling summary: 80/120 task successes.
- No memory: 20/120 task successes.
- ACE vs rolling gain: 33.333 percentage points; paired 95% CI lower bound 33.333 points.
- ACE/rolling cost per successful task ratio: 0.636; p95 latency ratio: 0.994.
- Temporal accuracy: 100.0%.

## Operational canary controls

Runtime canary controls are implemented and verified: default off, deterministic
5% allocation, tenant/task allowlists, low-risk
admission only, a kill-switch check on every admission, and hard-invariant auto-stop.
After 20 paired outcomes, task-success, cost-per-success, and p95-latency regressions
also activate the switch at the preregistered limits.
A shared SQLite reference drill and a PostgreSQL backend are implemented. Production
multi-host propagation, alert delivery, and rollback timing remain external gates.

## Published paired results (regression-only)

- Agent Context Engine: 140/160 task successes (87.5%).
- Rolling summary: 139/160 task successes (86.875%).
- No memory: 20/160 task successes (12.5%).
- ACE vs rolling-summary gain: 0.625 percentage points; McNemar p=1.0.
- ACE/rolling cost per successful task ratio: 1.224.
- Temporal successes: ACE 0/20; rolling summary 0/20.

These 160 cases are regression-only. They show strong value versus no memory,
but not a meaningful or statistically defensible advantage over rolling summary.

## Remaining blocking evidence

- External engineer reproduction is still missing.
- `hosted_ci_verified`.
- `main_branch_protected`.
- `observability_ready`.
- `on_call_owner_assigned`.
- `retention_approved`.
- `rollback_drill_passed`.
- `signed_release_verified`.

Independent reproduction remains distinct from the repository's own evidence run;
no maintainer-authored attestation may satisfy that gate.
