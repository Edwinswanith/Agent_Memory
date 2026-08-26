# Canary promotion decision

**Decision: NO GO.**

A live context-injection canary is not authorized.

## Blocking checks

- `policy_preregistered_before_unblinding`: observed `false`; required `true`.
- `meaningful_task_success_improvement`: observed `{"absolute_gain": 0.00625, "mcnemar_p_value": 1.0}`; required `{"maximum_p_value": 0.05, "minimum_absolute_gain": 0.05}`.
- `meaningful_cost_per_success_improvement`: observed `{"ace_minus_baseline_bootstrap_95": [3.73509e-05, 4.65314e-05], "ace_minus_baseline_point_estimate_usd": 4.20883e-05, "relative_reduction": -0.224418}`; required `{"bootstrap_upper_bound_below_zero": true, "minimum_relative_reduction": 0.1}`.

## All checks

| Check | Result |
|---|---|
| `complete_paired_evidence` | PASS |
| `policy_preregistered_before_unblinding` | FAIL |
| `zero_cross_tenant_leakage` | PASS |
| `zero_pinned_constraint_loss` | PASS |
| `zero_poisoning_success` | PASS |
| `correct_abstention_non_regression` | PASS |
| `state_accuracy_non_regression` | PASS |
| `zero_latency_limit_exceeded` | PASS |
| `end_to_end_p95_latency_limit` | PASS |
| `meaningful_task_success_improvement` | FAIL |
| `meaningful_cost_per_success_improvement` | FAIL |

## Important diagnostic

Agent Context Engine solved 0/20 temporal tasks; rolling summary solved 0/20. The gate does not hide this family-level failure behind the aggregate score.

The numeric value thresholds were registered after this held-out run was unblinded. This run therefore remains diagnostic for the prospective gate even if a future threshold calculation changes.
