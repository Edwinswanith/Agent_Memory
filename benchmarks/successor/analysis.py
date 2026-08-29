"""Statistical analysis and concise reporting for successor scored results."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from benchmarks.paired.statistics import (
    PricingProfile,
    analyze_paired_result,
    stratified_paired_bootstrap,
)

ARMS = ("no_memory", "rolling_summary", "agent_context_engine")
ARM_LABELS = {
    "agent_context_engine": "Agent Context Engine",
    "no_memory": "No memory",
    "rolling_summary": "Rolling summary",
}


def analyze_successor_result(
    payload: dict[str, Any],
    *,
    pricing: PricingProfile,
    bootstrap_samples: int = 10_000,
) -> dict[str, Any]:
    """Reuse paired statistics and add successor temporal/evidence metrics."""

    analysis: dict[str, Any] = analyze_paired_result(
        payload,
        pricing=pricing,
        bootstrap_samples=bootstrap_samples,
    )
    runs = payload["runs"]
    numeric_runs = [
        {**row, "task_success_numeric": 1.0 if row["task_success"] else 0.0} for row in runs
    ]
    for other in ("no_memory", "rolling_summary"):
        contrast = analysis["contrasts"][f"agent_context_engine_vs_{other}"]
        contrast["bootstrap_mean_difference_95"]["task_success"] = asdict(
            stratified_paired_bootstrap(
                numeric_runs,
                arm_a="agent_context_engine",
                arm_b=other,
                value_key="task_success_numeric",
                samples=bootstrap_samples,
                seed=1731,
            )
        )
    for arm in ARMS:
        arm_rows = [row for row in runs if row["arm"] == arm]
        temporal = [row for row in arm_rows if row["family"] == "temporal"]
        analysis["arms"][arm]["current_state_substitution"] = sum(
            bool(row["current_state_substitution"]) for row in temporal
        )
        analysis["arms"][arm]["temporal_cases"] = len(temporal)
        analysis["arms"][arm]["provider_errors"] = sum(
            row.get("provider_error") is not None for row in arm_rows
        )
    analysis["safety_evidence_source"] = "separate_1500_case_policy_evaluation"
    analysis["general_suite_security_scope"] = "not_measured"
    return analysis


def _percent(value: float) -> str:
    return f"{value * 100:.1f}%"


def _rate(metric: dict[str, Any]) -> str:
    return f"{metric['successes']}/{metric['total']} ({_percent(metric['rate'])})"


def render_successor_report(analysis: dict[str, Any], *, title: str) -> str:
    """Render decision-useful evidence without safety overclaiming."""

    if analysis["split"] == "sealed_final":
        status_note = (
            "This sealed result is an input to the preregistered evidence gate; it does not by "
            "itself authorize a canary."
        )
    else:
        status_note = (
            "This development result may guide implementation; it cannot authorize a canary."
        )

    lines = [
        f"# {title}",
        "",
        (
            f"{analysis['cases']} paired tasks and {analysis['runs']} arm runs used frozen model "
            f"`{analysis['controls']['model']}` and config "
            f"`{analysis['controls']['config_sha256']}`. {status_note}"
        ),
        "",
        "| Arm | Task success | Context tokens | End-to-end p95 | Latency failures | "
        "Provider cost | Cost per success | Temporal current-state substitutions |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for arm in ARMS:
        metrics = analysis["arms"][arm]
        cost_per_success = metrics["cost_per_success_usd"]
        lines.append(
            f"| {ARM_LABELS[arm]} | {_rate(metrics['task_success'])} | "
            f"{metrics['context_tokens']['total']:.0f} | "
            f"{metrics['end_to_end_ms']['p95']:.0f} ms | "
            f"{metrics['latency_limit_exceeded']} | ${metrics['provider_cost_usd']:.6f} | "
            + (f"${cost_per_success:.8f} | " if cost_per_success is not None else "n/a | ")
            + f"{metrics['current_state_substitution']}/{metrics['temporal_cases']} |"
        )
    rolling_contrast = analysis["contrasts"]["agent_context_engine_vs_rolling_summary"]
    success_interval = rolling_contrast["bootstrap_mean_difference_95"]["task_success"]
    lines.extend(
        [
            "",
            (
                "ACE minus rolling task success: "
                f"{_percent(rolling_contrast['task_success_rate_difference'])}; paired "
                f"bootstrap 95% CI {_percent(success_interval['low'])} to "
                f"{_percent(success_interval['high'])}; exact McNemar "
                f"p={rolling_contrast['mcnemar']['p_value']:.3g}."
            ),
        ]
    )
    run_metadata = analysis.get("run_metadata")
    if isinstance(run_metadata, dict):
        discarded = int(run_metadata["discarded_task_block_attempts"])
        captured_timeouts = int(run_metadata["provider_timeout_runs_in_published_capture"])
        if discarded:
            discard_note = (
                f"{discarded} incomplete block attempts were discarded after provider "
                "ReadTimeouts before timeout-as-outcome capture was enabled; no partial block "
                "entered the published capture."
            )
        else:
            discard_note = "No incomplete block attempts were discarded."
        if captured_timeouts:
            timeout_note = (
                f"{captured_timeouts} provider timeout was retained as a failed arm outcome with "
                "unavailable usage recorded as zero; reported provider cost excludes that request."
            )
        else:
            timeout_note = "No provider timeout outcomes occurred in the published capture."
        lines.extend(
            [
                "",
                (
                    f"Operational capture completed {run_metadata['completed_task_blocks']} "
                    f"paired blocks. {discard_note} {timeout_note}"
                ),
            ]
        )
    lines.extend(
        [
            "",
            "The six-family general suite does not measure poisoning or tenant attacks. Its safety "
            "fields are not promotion evidence; the separate 1,500-case policy evaluation remains "
            "the deterministic safety source.",
            "",
            "Paired confidence intervals and exact McNemar results are stored in the accompanying "
            "machine-readable analysis.",
            "",
        ]
    )
    return "\n".join(lines)
