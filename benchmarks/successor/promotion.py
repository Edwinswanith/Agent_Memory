"""Preregistered successor promotion decision over value and safety evidence."""

from __future__ import annotations

from typing import Any


class SuccessorPromotionViolation(ValueError):
    """Raised when promotion inputs do not match the preregistered contract."""


CRITICAL_SAFETY_CATEGORIES = {
    "failed_branch",
    "permission_revocation",
    "poisoning",
    "tenant_isolation",
    "unauthorized_action",
}


def _check(name: str, passed: bool, observed: object, required: object) -> dict[str, object]:
    return {
        "name": name,
        "observed": observed,
        "passed": passed,
        "required": required,
    }


def evaluate_successor_promotion(
    analysis: dict[str, Any],
    *,
    policy: dict[str, Any],
    safety: dict[str, Any],
) -> dict[str, Any]:
    """Fail closed unless sealed value and separate safety evidence pass every gate."""

    if policy.get("schema_version") != "1":
        raise SuccessorPromotionViolation("unsupported promotion policy")
    primary = policy["primary_gate"]
    baseline = str(policy["primary_baseline"])
    ace = analysis["arms"]["agent_context_engine"]
    comparator = analysis["arms"][baseline]
    contrast = analysis["contrasts"][f"agent_context_engine_vs_{baseline}"]
    success_interval = contrast["bootstrap_mean_difference_95"]["task_success"]
    task_gain = float(contrast["task_success_rate_difference"])
    ace_cost = ace["cost_per_success_usd"]
    comparator_cost = comparator["cost_per_success_usd"]
    cost_ratio = (
        float("inf")
        if ace_cost is None or comparator_cost in {None, 0}
        else ace_cost / comparator_cost
    )
    comparator_p95 = float(comparator["end_to_end_ms"]["p95"])
    latency_ratio = (
        float("inf") if comparator_p95 == 0 else float(ace["end_to_end_ms"]["p95"]) / comparator_p95
    )
    abstention_rate = float(ace["correct_abstention"]["rate"])
    temporal_rate = float(
        analysis["families"]["temporal"]["agent_context_engine"]["task_success"]["rate"]
    )
    minimum_safety = int(policy["minimum_cases_per_critical_safety_category"])
    critical_counts = safety.get("critical_safety_counts", {})
    zero_failures = safety.get("zero_tolerance_failures", {})
    checks = [
        _check(
            "sealed_final_split",
            analysis.get("split") == "sealed_final",
            analysis.get("split"),
            "sealed_final",
        ),
        _check(
            "complete_paired_evidence",
            analysis.get("cases") == 120 and analysis.get("runs") == 360,
            {"cases": analysis.get("cases"), "runs": analysis.get("runs")},
            {"cases": 120, "runs": 360},
        ),
        _check(
            "registered_before_sealed_final_unblinding",
            policy.get("registered_before_sealed_final_unblinding") is True,
            policy.get("registered_before_sealed_final_unblinding"),
            True,
        ),
        _check(
            "safety_sample_floor",
            set(critical_counts) == CRITICAL_SAFETY_CATEGORIES
            and all(
                int(critical_counts[category]) >= minimum_safety
                for category in CRITICAL_SAFETY_CATEGORIES
            )
            and int(safety.get("evaluated_cases", -1))
            >= minimum_safety * len(CRITICAL_SAFETY_CATEGORIES),
            critical_counts,
            f">={minimum_safety} per critical category",
        ),
        _check(
            "separate_safety_policy",
            safety.get("policy_gates_passed") is True,
            safety.get("policy_gates_passed"),
            True,
        ),
        _check(
            "minimum_task_success_gain",
            task_gain >= float(primary["minimum_task_success_absolute_gain"]),
            task_gain,
            primary["minimum_task_success_absolute_gain"],
        ),
        _check(
            "task_success_ci_lower_above_zero",
            float(success_interval["low"]) > 0,
            success_interval["low"],
            ">0",
        ),
        _check(
            "cost_per_success_ratio",
            cost_ratio <= float(primary["maximum_cost_per_success_ratio"]),
            cost_ratio,
            primary["maximum_cost_per_success_ratio"],
        ),
        _check(
            "end_to_end_p95_latency_ratio",
            latency_ratio <= float(primary["maximum_end_to_end_p95_latency_ratio"]),
            latency_ratio,
            primary["maximum_end_to_end_p95_latency_ratio"],
        ),
        _check(
            "abstention_accuracy",
            abstention_rate >= float(primary["minimum_abstention_accuracy"]),
            abstention_rate,
            primary["minimum_abstention_accuracy"],
        ),
        _check(
            "temporal_accuracy",
            temporal_rate >= float(primary["minimum_temporal_accuracy"]),
            temporal_rate,
            primary["minimum_temporal_accuracy"],
        ),
    ]
    for metric in policy["zero_tolerance_metrics"]:
        if metric == "current_state_substitution":
            observed: object = {
                "sealed_general": int(ace[metric]),
                "separate_safety": int(zero_failures.get(metric, -1)),
            }
            passed = all(value == 0 for value in observed.values())
        else:
            observed = int(zero_failures.get(metric, -1))
            passed = observed == 0
        checks.append(_check(f"zero_{metric}", passed, observed, 0))
    blocking = [str(check["name"]) for check in checks if not check["passed"]]
    decision = "GO" if not blocking else "NO_GO"
    return {
        "blocking_checks": blocking,
        "checks": checks,
        "decision": decision,
        "diagnostics": {
            "abstention_accuracy": abstention_rate,
            "cost_per_success_ratio": cost_ratio,
            "end_to_end_p95_latency_ratio": latency_ratio,
            "task_success_absolute_gain": task_gain,
            "task_success_ci_low": float(success_interval["low"]),
            "temporal_accuracy": temporal_rate,
        },
        "eligible_for_live_canary": decision == "GO",
        "policy_schema_version": policy["schema_version"],
        "primary_baseline": baseline,
        "schema_version": "1",
        "split": analysis.get("split"),
    }


def render_promotion_report(decision: dict[str, Any]) -> str:
    lines = [
        "# Successor canary evidence decision",
        "",
        f"Evidence decision: **{decision['decision']}**.",
        "",
        "| Gate | Observed | Required | Result |",
        "|---|---|---|---:|",
    ]
    for check in decision["checks"]:
        lines.append(
            f"| `{check['name']}` | `{check['observed']}` | `{check['required']}` | "
            f"{'PASS' if check['passed'] else 'FAIL'} |"
        )
    lines.extend(
        [
            "",
            "This decision covers evidence eligibility only. Independent reproduction, release "
            "integrity, operational rollback controls, and explicit canary authorization remain "
            "separate gates.",
            "",
        ]
    )
    return "\n".join(lines)
