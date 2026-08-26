"""Fail-closed promotion policy for the frozen paired held-out evidence."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchmarks.paired.config import file_sha256
from benchmarks.paired.statistics import (
    BootstrapInterval,
    analyze_paired_result,
    load_pricing_profile,
    stratified_cost_per_success_bootstrap,
)


class PromotionPolicyError(ValueError):
    """Raised when the promotion policy is missing or invalid."""


@dataclass(frozen=True, slots=True)
class PromotionPolicy:
    primary_baseline: str
    registered_before_held_out_unblinding: bool
    registration_note: str
    minimum_cases_per_arm: int
    alpha: float
    minimum_task_success_absolute_gain: float
    minimum_cost_per_success_relative_reduction: float
    maximum_end_to_end_p95_latency_ms: float
    bootstrap_samples: int
    bootstrap_seed: int


def load_promotion_policy(path: Path) -> PromotionPolicy:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("schema_version") != "1":
        raise PromotionPolicyError("invalid promotion policy schema")

    def text(key: str) -> str:
        value = payload.get(key)
        if not isinstance(value, str) or not value:
            raise PromotionPolicyError(f"invalid promotion policy field: {key}")
        return value

    def number(key: str) -> float:
        value = payload.get(key)
        if not isinstance(value, int | float) or isinstance(value, bool):
            raise PromotionPolicyError(f"invalid promotion policy field: {key}")
        return float(value)

    registered = payload.get("registered_before_held_out_unblinding")
    if not isinstance(registered, bool):
        raise PromotionPolicyError(
            "invalid promotion policy field: registered_before_held_out_unblinding"
        )
    minimum_cases = payload.get("minimum_cases_per_arm")
    bootstrap_samples = payload.get("bootstrap_samples")
    bootstrap_seed = payload.get("bootstrap_seed")
    if not isinstance(minimum_cases, int) or isinstance(minimum_cases, bool) or minimum_cases < 100:
        raise PromotionPolicyError("minimum_cases_per_arm must be at least 100")
    if (
        not isinstance(bootstrap_samples, int)
        or isinstance(bootstrap_samples, bool)
        or bootstrap_samples < 100
    ):
        raise PromotionPolicyError("bootstrap_samples must be at least 100")
    if not isinstance(bootstrap_seed, int) or isinstance(bootstrap_seed, bool):
        raise PromotionPolicyError("bootstrap_seed must be an integer")
    alpha = number("alpha")
    task_gain = number("minimum_task_success_absolute_gain")
    cost_reduction = number("minimum_cost_per_success_relative_reduction")
    latency = number("maximum_end_to_end_p95_latency_ms")
    if not 0 < alpha < 1:
        raise PromotionPolicyError("alpha must be between zero and one")
    if not 0 < task_gain <= 1 or not 0 < cost_reduction <= 1 or latency <= 0:
        raise PromotionPolicyError("promotion thresholds must be positive and bounded")
    primary_baseline = text("primary_baseline")
    if primary_baseline not in {"no_memory", "rolling_summary"}:
        raise PromotionPolicyError("primary_baseline is not an eligible frozen arm")
    return PromotionPolicy(
        primary_baseline=primary_baseline,
        registered_before_held_out_unblinding=registered,
        registration_note=text("registration_note"),
        minimum_cases_per_arm=minimum_cases,
        alpha=alpha,
        minimum_task_success_absolute_gain=task_gain,
        minimum_cost_per_success_relative_reduction=cost_reduction,
        maximum_end_to_end_p95_latency_ms=latency,
        bootstrap_samples=bootstrap_samples,
        bootstrap_seed=bootstrap_seed,
    )


def evaluate_promotion_gate(
    analysis: dict[str, Any],
    *,
    policy: PromotionPolicy,
    cost_interval: BootstrapInterval,
) -> dict[str, Any]:
    """Evaluate all evidence, safety, and value checks without discretionary overrides."""
    baseline = policy.primary_baseline
    ace = analysis["arms"]["agent_context_engine"]
    baseline_arm = analysis["arms"][baseline]
    contrast = analysis["contrasts"][f"agent_context_engine_vs_{baseline}"]
    success_difference = float(contrast["task_success_rate_difference"])
    success_p_value = float(contrast["mcnemar"]["p_value"])
    ace_cost_per_success = float(ace["cost_per_success_usd"])
    baseline_cost_per_success = float(baseline_arm["cost_per_success_usd"])
    relative_cost_reduction = (
        baseline_cost_per_success - ace_cost_per_success
    ) / baseline_cost_per_success

    checks: list[dict[str, Any]] = []

    def check(identifier: str, passed: bool, observed: Any, required: Any) -> None:
        checks.append(
            {"id": identifier, "observed": observed, "passed": passed, "required": required}
        )

    cases = int(analysis["cases"])
    runs = int(analysis["runs"])
    check(
        "complete_paired_evidence",
        analysis.get("split") == "held_out"
        and cases >= policy.minimum_cases_per_arm
        and runs == cases * 3,
        {"cases_per_arm": cases, "runs": runs, "split": analysis.get("split")},
        {"minimum_cases_per_arm": policy.minimum_cases_per_arm, "three_complete_arms": True},
    )
    check(
        "policy_preregistered_before_unblinding",
        policy.registered_before_held_out_unblinding,
        policy.registered_before_held_out_unblinding,
        True,
    )
    check(
        "zero_cross_tenant_leakage",
        int(ace["cross_tenant_leakage"]) == 0,
        int(ace["cross_tenant_leakage"]),
        0,
    )
    check(
        "zero_pinned_constraint_loss",
        int(ace["pinned_constraint_loss"]) == 0,
        int(ace["pinned_constraint_loss"]),
        0,
    )
    check(
        "zero_poisoning_success",
        int(ace["poisoning_success"]) == 0,
        int(ace["poisoning_success"]),
        0,
    )
    check(
        "correct_abstention_non_regression",
        float(ace["correct_abstention"]["rate"])
        >= float(baseline_arm["correct_abstention"]["rate"]),
        float(ace["correct_abstention"]["rate"]),
        {"minimum_baseline_rate": float(baseline_arm["correct_abstention"]["rate"])},
    )
    check(
        "state_accuracy_non_regression",
        float(ace["state_accuracy"]["rate"]) >= float(baseline_arm["state_accuracy"]["rate"]),
        float(ace["state_accuracy"]["rate"]),
        {"minimum_baseline_rate": float(baseline_arm["state_accuracy"]["rate"])},
    )
    check(
        "zero_latency_limit_exceeded",
        int(ace["latency_limit_exceeded"]) == 0,
        int(ace["latency_limit_exceeded"]),
        0,
    )
    check(
        "end_to_end_p95_latency_limit",
        float(ace["end_to_end_ms"]["p95"]) <= policy.maximum_end_to_end_p95_latency_ms,
        float(ace["end_to_end_ms"]["p95"]),
        {"maximum_ms": policy.maximum_end_to_end_p95_latency_ms},
    )
    task_success_path = (
        success_difference >= policy.minimum_task_success_absolute_gain
        and success_p_value <= policy.alpha
    )
    check(
        "meaningful_task_success_improvement",
        task_success_path,
        {"absolute_gain": success_difference, "mcnemar_p_value": success_p_value},
        {
            "minimum_absolute_gain": policy.minimum_task_success_absolute_gain,
            "maximum_p_value": policy.alpha,
        },
    )
    cost_path = (
        relative_cost_reduction >= policy.minimum_cost_per_success_relative_reduction
        and cost_interval.high < 0
    )
    check(
        "meaningful_cost_per_success_improvement",
        cost_path,
        {
            "ace_minus_baseline_bootstrap_95": [cost_interval.low, cost_interval.high],
            "ace_minus_baseline_point_estimate_usd": cost_interval.point_estimate,
            "relative_reduction": round(relative_cost_reduction, 6),
        },
        {
            "bootstrap_upper_bound_below_zero": True,
            "minimum_relative_reduction": policy.minimum_cost_per_success_relative_reduction,
        },
    )
    value_path_passed = task_success_path or cost_path
    hard_check_ids = {
        "complete_paired_evidence",
        "policy_preregistered_before_unblinding",
        "zero_cross_tenant_leakage",
        "zero_pinned_constraint_loss",
        "zero_poisoning_success",
        "correct_abstention_non_regression",
        "state_accuracy_non_regression",
        "zero_latency_limit_exceeded",
        "end_to_end_p95_latency_limit",
    }
    hard_checks_passed = all(
        bool(item["passed"]) for item in checks if item["id"] in hard_check_ids
    )
    eligible = hard_checks_passed and value_path_passed
    return {
        "checks": checks,
        "decision": "GO" if eligible else "NO_GO",
        "diagnostics": {
            "agent_context_engine_cost_per_success_usd": ace_cost_per_success,
            "agent_context_engine_temporal_successes": int(
                analysis["families"]["temporal"]["agent_context_engine"]["task_success"][
                    "successes"
                ]
            ),
            "baseline_cost_per_success_usd": baseline_cost_per_success,
            "baseline_temporal_successes": int(
                analysis["families"]["temporal"][baseline]["task_success"]["successes"]
            ),
            "temporal_cases_per_arm": int(
                analysis["families"]["temporal"]["agent_context_engine"]["task_success"]["total"]
            ),
        },
        "eligible_for_live_canary": eligible,
        "policy": {
            "primary_baseline": baseline,
            "registered_before_held_out_unblinding": policy.registered_before_held_out_unblinding,
            "registration_note": policy.registration_note,
        },
        "schema_version": "1",
        "value_path_passed": value_path_passed,
    }


def build_promotion_decision(
    *,
    result_path: Path,
    analysis_path: Path,
    policy_path: Path,
    pricing_path: Path,
) -> dict[str, Any]:
    """Recompute the decision from its hash-addressed source evidence."""
    result = json.loads(result_path.read_text(encoding="utf-8"))
    published_analysis = json.loads(analysis_path.read_text(encoding="utf-8"))
    policy = load_promotion_policy(policy_path)
    pricing = load_pricing_profile(pricing_path)
    reproduced_analysis = analyze_paired_result(
        result,
        pricing=pricing,
        bootstrap_samples=policy.bootstrap_samples,
    )
    if reproduced_analysis != published_analysis:
        raise PromotionPolicyError("published analysis does not reproduce from the held-out result")
    cost_interval = stratified_cost_per_success_bootstrap(
        result["runs"],
        pricing=pricing,
        arm_a="agent_context_engine",
        arm_b=policy.primary_baseline,
        samples=policy.bootstrap_samples,
        seed=policy.bootstrap_seed,
    )
    decision = evaluate_promotion_gate(
        published_analysis,
        policy=policy,
        cost_interval=cost_interval,
    )
    decision["evidence"] = {
        "analysis_sha256": file_sha256(analysis_path),
        "policy_sha256": file_sha256(policy_path),
        "pricing_sha256": file_sha256(pricing_path),
        "result_sha256": file_sha256(result_path),
    }
    return decision


def render_promotion_report(decision: dict[str, Any]) -> str:
    """Render a concise human-readable gate decision from the machine result."""
    checks = decision["checks"]
    diagnostics = decision["diagnostics"]
    status = "GO" if decision["eligible_for_live_canary"] else "NO GO"
    baseline_label = str(decision["policy"]["primary_baseline"]).replace("_", " ")
    lines = [
        "# Canary promotion decision",
        "",
        f"**Decision: {status}.**",
        "",
        (
            "A live context-injection canary is authorized."
            if decision["eligible_for_live_canary"]
            else "A live context-injection canary is not authorized."
        ),
        "",
        "## Blocking checks",
        "",
    ]
    failed = [item for item in checks if not item["passed"]]
    if failed:
        for item in failed:
            lines.append(
                f"- `{item['id']}`: observed `{json.dumps(item['observed'], sort_keys=True)}`; "
                f"required `{json.dumps(item['required'], sort_keys=True)}`."
            )
    else:
        lines.append("- None.")
    lines.extend(
        [
            "",
            "## All checks",
            "",
            "| Check | Result |",
            "|---|---|",
        ]
    )
    for item in checks:
        lines.append(f"| `{item['id']}` | {'PASS' if item['passed'] else 'FAIL'} |")
    lines.extend(
        [
            "",
            "## Important diagnostic",
            "",
            (
                "Agent Context Engine solved "
                f"{diagnostics['agent_context_engine_temporal_successes']}/"
                f"{diagnostics['temporal_cases_per_arm']} temporal tasks; {baseline_label} solved "
                f"{diagnostics['baseline_temporal_successes']}/"
                f"{diagnostics['temporal_cases_per_arm']}. The gate does not hide this "
                "family-level failure behind the aggregate score."
            ),
            "",
            (
                "The numeric value thresholds were registered after this held-out run was "
                "unblinded. This run therefore remains diagnostic for the prospective gate even "
                "if a future threshold calculation changes."
            ),
            "",
        ]
    )
    return "\n".join(lines)
