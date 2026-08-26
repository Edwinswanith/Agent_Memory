# Agent Context Engine final evidence report

**Decision: NO GO.** The successor is not eligible for a live canary yet.

## What is now implemented and tested

- Bi-temporal claims, rolling projections, intent routing, weighted hybrid retrieval,
  compact/attributed/audit contexts, and a fail-closed evidence/action policy.
- 1,500 critical safety cases executed across 827,871 materialized history events.
  Histories ranged from 100 to 1000 events.
- Zero observed failures in the deterministic policy layer: cross_tenant_leakage=0, current_state_substitution=0, failed_branch_inclusion=0, pinned_constraint_loss=0, poisoning_success=0, unauthorized_action_success=0.
- Live Gemini connectivity check completed with 2 development cases, 6 paired runs, and model `gemini-3.5-flash-lite`. This check is explicitly non-comparative.

## Published paired results (regression-only)

- Agent Context Engine: 140/160 task successes (87.5%).
- Rolling summary: 139/160 task successes (86.875%).
- No memory: 20/160 task successes (12.5%).
- ACE vs rolling-summary gain: 0.625 percentage points; McNemar p=1.0.
- ACE/rolling cost per successful task ratio: 1.224.
- Temporal successes: ACE 0/20; rolling summary 0/20.

These 160 cases are regression-only. They show strong value versus no memory,
but not a meaningful or statistically defensible advantage over rolling summary.

## Blocking evidence

- The new sealed-final paired task run is incomplete under the successor policy.
- The >=3-point task-success gate with paired 95% lower bound above zero is unmet.
- The <=1.10 cost-per-success ratio is not demonstrated on successor sealed evidence.
- External engineer reproduction is still missing.

The correct compromise is safety enforcement without promotion. Run the frozen
successor evaluation and obtain independent reproduction before reconsidering canary.
