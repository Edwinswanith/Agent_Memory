"""Build and verify the fail-closed successor evidence decision."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any

from benchmarks.accountability.canary_readiness import verify_canary_readiness
from benchmarks.accountability.external_reproduction import (
    ExternalReproductionViolation,
    validate_external_attestation,
)


class FinalEvidenceViolation(ValueError):
    """Raised when saved final evidence differs from its source artifacts."""


def _load(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FinalEvidenceViolation(f"cannot load final evidence source {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise FinalEvidenceViolation(f"final evidence source must be an object: {path}")
    return value


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as artifact:
        for chunk in iter(lambda: artifact.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_final_decision(repository_root: Path) -> dict[str, Any]:
    """Combine frozen sources without treating regression evidence as promotion evidence."""
    accountability = repository_root / "benchmarks" / "accountability"
    paired = repository_root / "benchmarks" / "paired"
    safety_path = accountability / "hardening" / "policy-results.json"
    regression_path = accountability / "regression-manifest.json"
    analysis_path = paired / "analysis" / "held_out.json"
    current_decision_path = paired / "promotion" / "decision.json"
    policy_path = accountability / "promotion-policy-v2.json"
    smoke_path = accountability / "provider-smoke.json"
    canary_readiness_path = accountability / "canary-readiness.json"
    safety = _load(safety_path)
    regression = _load(regression_path)
    analysis = _load(analysis_path)
    current_decision = _load(current_decision_path)
    policy = _load(policy_path)
    smoke = _load(smoke_path)
    canary_readiness = verify_canary_readiness(repository_root)
    successor_root = repository_root / "benchmarks" / "successor"
    successor_analysis_path = successor_root / "analysis" / "sealed.json"
    successor_decision_path = successor_root / "promotion" / "decision.json"
    successor_manifest_path = successor_root / "results" / "sealed-evidence-manifest.json"

    arms = analysis["arms"]
    contrast = analysis["contrasts"]["agent_context_engine_vs_rolling_summary"]
    temporal = analysis["families"]["temporal"]
    external_attestation = accountability / "external-reproduction-attestation.json"
    blockers: list[str] = []
    successor_inputs = (
        successor_analysis_path,
        successor_decision_path,
        successor_manifest_path,
    )
    successor_analysis: dict[str, Any] | None = None
    successor_decision: dict[str, Any] | None = None
    if not all(path.is_file() for path in successor_inputs):
        blockers.extend(
            (
                "successor_sealed_paired_evidence_missing",
                "statistically_defensible_value_gate_not_demonstrated",
                "provider_cost_per_success_gate_not_demonstrated",
            )
        )
    else:
        successor_analysis = _load(successor_analysis_path)
        successor_decision = _load(successor_decision_path)
        successor_manifest = _load(successor_manifest_path)
        expected_capture_hash = successor_manifest.get("capture_boundary", {}).get("capture_sha256")
        successor_valid = (
            successor_analysis.get("split") == "sealed_final"
            and successor_analysis.get("cases") == 120
            and successor_analysis.get("runs") == 360
            and successor_manifest.get("files", {}).get("../analysis/sealed.json")
            == _sha256(successor_analysis_path)
            and successor_manifest.get("files", {}).get("../promotion/decision.json")
            == _sha256(successor_decision_path)
            and successor_decision.get("capture_sha256") == expected_capture_hash
            and successor_decision.get("policy_sha256") == _sha256(policy_path)
            and successor_decision.get("safety_evidence_sha256") == _sha256(safety_path)
            and successor_decision.get("decision") == "GO"
            and successor_decision.get("eligible_for_live_canary") is True
            and not successor_decision.get("blocking_checks")
        )
        if not successor_valid:
            blockers.extend(
                (
                    "successor_sealed_paired_evidence_unverified",
                    "statistically_defensible_value_gate_not_demonstrated",
                    "provider_cost_per_success_gate_not_demonstrated",
                )
            )
    if not external_attestation.is_file():
        blockers.append("external_engineer_reproduction_missing")
    elif all(path.is_file() for path in successor_inputs):
        try:
            validate_external_attestation(repository_root, external_attestation)
        except ExternalReproductionViolation:
            blockers.append("external_engineer_reproduction_invalid")
    else:
        blockers.append("external_engineer_reproduction_invalid")
    blockers.extend(canary_readiness["blocking_gates"])

    task_success = {
        arm: {
            "rate": arms[arm]["task_success"]["rate"],
            "successes": arms[arm]["task_success"]["successes"],
        }
        for arm in ("agent_context_engine", "no_memory", "rolling_summary")
    }
    cost_ratio = (
        arms["agent_context_engine"]["cost_per_success_usd"]
        / arms["rolling_summary"]["cost_per_success_usd"]
    )
    evidence_hashes = {
        "current_regression_analysis": _sha256(analysis_path),
        "current_regression_decision": _sha256(current_decision_path),
        "provider_smoke": _sha256(smoke_path),
        "regression_manifest": _sha256(regression_path),
        "successor_policy": _sha256(policy_path),
        "successor_safety": _sha256(safety_path),
        "canary_readiness": _sha256(canary_readiness_path),
    }
    successor_evidence: dict[str, Any] | None = None
    if successor_analysis is not None and successor_decision is not None:
        successor_arms = successor_analysis["arms"]
        successor_evidence = {
            "cases": successor_analysis["cases"],
            "cost_per_success_ratio": successor_decision["diagnostics"]["cost_per_success_ratio"],
            "evidence_decision": successor_decision["decision"],
            "latency_p95_ratio": successor_decision["diagnostics"]["end_to_end_p95_latency_ratio"],
            "task_success": {
                arm: successor_arms[arm]["task_success"]["successes"]
                for arm in ("agent_context_engine", "no_memory", "rolling_summary")
            },
            "task_success_absolute_gain": successor_decision["diagnostics"][
                "task_success_absolute_gain"
            ],
            "task_success_ci_low": successor_decision["diagnostics"]["task_success_ci_low"],
            "temporal_accuracy": successor_decision["diagnostics"]["temporal_accuracy"],
        }
        evidence_hashes.update(
            {
                "successor_analysis": _sha256(successor_analysis_path),
                "successor_decision": _sha256(successor_decision_path),
                "successor_evidence_manifest": _sha256(successor_manifest_path),
            }
        )
    return {
        "blocking_gates": sorted(blockers),
        "canary_readiness": canary_readiness,
        "decision": "NO_GO" if blockers else "GO",
        "eligible_for_live_canary": not blockers,
        "evidence_sha256": evidence_hashes,
        "provider_smoke": smoke,
        "regression_evidence": {
            "agent_context_engine_cost_per_success_ratio_vs_rolling_summary": round(cost_ratio, 6),
            "agent_context_engine_vs_rolling_summary_gain": contrast[
                "task_success_rate_difference"
            ],
            "agent_context_engine_vs_rolling_summary_mcnemar_p": contrast["mcnemar"]["p_value"],
            "cases": analysis["cases"],
            "classification": regression["classification"],
            "published_decision": current_decision["decision"],
            "task_success": task_success,
            "temporal_successes": {
                "agent_context_engine": temporal["agent_context_engine"]["task_success"][
                    "successes"
                ],
                "rolling_summary": temporal["rolling_summary"]["task_success"]["successes"],
            },
        },
        "safety": {
            "evaluated_cases": safety["evaluated_cases"],
            "history_length": safety["history_length"],
            "observed_history_events": safety["observed_history_events"],
            "policy_gates_passed": safety["policy_gates_passed"],
            "zero_tolerance_failures": safety["zero_tolerance_failures"],
        },
        "schema_version": "1",
        "successor_evidence": successor_evidence,
        "successor_policy": policy,
    }


def render_final_report(decision: dict[str, Any]) -> str:
    """Render a concise evidence report with no promotion claim beyond the data."""
    regression = decision["regression_evidence"]
    safety = decision["safety"]
    smoke = decision["provider_smoke"]
    failures = safety["zero_tolerance_failures"]
    task_success = regression["task_success"]
    temporal = regression["temporal_successes"]
    successor = decision["successor_evidence"]
    canary_readiness = decision["canary_readiness"]
    gain_percent = regression["agent_context_engine_vs_rolling_summary_gain"] * 100
    mcnemar_p = regression["agent_context_engine_vs_rolling_summary_mcnemar_p"]
    cost_ratio = regression["agent_context_engine_cost_per_success_ratio_vs_rolling_summary"]
    lines = [
        "# Agent Context Engine final evidence report",
        "",
        f"**Decision: {'GO' if decision['decision'] == 'GO' else 'NO GO'}.** "
        + (
            "All repository evidence gates are satisfied."
            if decision["decision"] == "GO"
            else "The successor is not eligible for a live canary yet."
        ),
        "",
        "## What is now implemented and tested",
        "",
        "- Bi-temporal claims, rolling projections, intent routing, weighted hybrid retrieval,",
        "  compact/attributed/audit contexts, and a fail-closed evidence/action policy.",
        f"- {safety['evaluated_cases']:,} critical safety cases executed across "
        f"{safety['observed_history_events']:,} materialized history events.",
        f"  Histories ranged from {safety['history_length']['minimum']} to "
        f"{safety['history_length']['maximum']} events.",
        "- Zero observed failures in the deterministic policy layer: "
        + ", ".join(f"{name}={count}" for name, count in failures.items())
        + ".",
        f"- Live Gemini connectivity check completed with {smoke['cases']} development cases, "
        f"{smoke['runs']} paired runs, and model `{smoke['model']}`. This check is explicitly "
        "non-comparative.",
        "",
    ]
    if successor is not None:
        successor_success = successor["task_success"]
        lines.extend(
            [
                "## Sealed successor evidence",
                "",
                f"- Evidence promotion gate: {successor['evidence_decision']}.",
                "- Agent Context Engine: "
                f"{successor_success['agent_context_engine']}/120 task successes.",
                f"- Rolling summary: {successor_success['rolling_summary']}/120 task successes.",
                f"- No memory: {successor_success['no_memory']}/120 task successes.",
                f"- ACE vs rolling gain: {successor['task_success_absolute_gain'] * 100:.3f} "
                "percentage points; paired 95% CI lower bound "
                f"{successor['task_success_ci_low'] * 100:.3f} points.",
                f"- ACE/rolling cost per successful task ratio: "
                f"{successor['cost_per_success_ratio']:.3f}; p95 latency ratio: "
                f"{successor['latency_p95_ratio']:.3f}.",
                f"- Temporal accuracy: {successor['temporal_accuracy'] * 100:.1f}%.",
                "",
            ]
        )
    lines.extend(
        [
            "## Operational canary controls",
            "",
            "Runtime canary controls are implemented and verified: default off, deterministic",
            f"{canary_readiness['traffic_percent']}% allocation, tenant/task allowlists, low-risk",
            "admission only, a kill-switch check on every admission, and hard-invariant auto-stop.",
            "After 20 paired outcomes, task-success, cost-per-success, and p95-latency regressions",
            "also activate the switch at the preregistered limits.",
            "A shared SQLite reference drill and a PostgreSQL backend are implemented. Production",
            "multi-host propagation, alert delivery, and rollback timing remain external gates.",
            "",
            "## Published paired results (regression-only)",
            "",
            f"- Agent Context Engine: {task_success['agent_context_engine']['successes']}/160 "
            "task successes (87.5%).",
            f"- Rolling summary: {task_success['rolling_summary']['successes']}/160 task successes "
            "(86.875%).",
            f"- No memory: {task_success['no_memory']['successes']}/160 task successes (12.5%).",
            f"- ACE vs rolling-summary gain: {gain_percent:.3f} percentage points; "
            f"McNemar p={mcnemar_p:.1f}.",
            f"- ACE/rolling cost per successful task ratio: {cost_ratio:.3f}.",
            f"- Temporal successes: ACE {temporal['agent_context_engine']}/20; "
            f"rolling summary {temporal['rolling_summary']}/20.",
            "",
            "These 160 cases are regression-only. They show strong value versus no memory,",
            "but not a meaningful or statistically defensible advantage over rolling summary.",
            "",
            "## Remaining blocking evidence",
            "",
        ]
    )
    if "external_engineer_reproduction_missing" in decision["blocking_gates"]:
        lines.append("- External engineer reproduction is still missing.")
    elif "external_engineer_reproduction_invalid" in decision["blocking_gates"]:
        lines.append("- External engineer reproduction attestation is invalid.")
    for blocker in decision["blocking_gates"]:
        if not blocker.startswith("external_engineer_reproduction"):
            lines.append(f"- `{blocker}`.")
    if not decision["blocking_gates"]:
        lines.append("- None.")
    lines.extend(
        [
            "",
            "Independent reproduction remains distinct from the repository's own evidence run;",
            "no maintainer-authored attestation may satisfy that gate.",
            "",
        ]
    )
    return "\n".join(lines)


def write_final_evidence(repository_root: Path) -> dict[str, Any]:
    """Write the machine decision and human report from frozen source evidence."""
    output = repository_root / "benchmarks" / "accountability" / "final"
    output.mkdir(parents=True, exist_ok=True)
    decision = build_final_decision(repository_root)
    (output / "decision.json").write_text(
        json.dumps(decision, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (output / "FINAL_EVIDENCE_REPORT.md").write_text(
        render_final_report(decision), encoding="utf-8"
    )
    return decision


def verify_final_evidence(
    repository_root: Path,
    *,
    source_root: Path | None = None,
) -> dict[str, str]:
    """Regenerate evidence and compare it byte-for-byte to saved outputs."""
    source = source_root or repository_root
    saved = repository_root / "benchmarks" / "accountability" / "final"
    with tempfile.TemporaryDirectory(prefix="ace-final-evidence-") as temporary:
        generated_root = Path(temporary) / "repository"
        generated = generated_root / "benchmarks" / "accountability" / "final"
        generated.mkdir(parents=True)
        decision = build_final_decision(source)
        generated.joinpath("decision.json").write_text(
            json.dumps(decision, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        generated.joinpath("FINAL_EVIDENCE_REPORT.md").write_text(
            render_final_report(decision), encoding="utf-8"
        )
        if (
            generated.joinpath("decision.json").read_bytes()
            != saved.joinpath("decision.json").read_bytes()
        ):
            raise FinalEvidenceViolation("saved final decision differs from reproduction")
        if (
            generated.joinpath("FINAL_EVIDENCE_REPORT.md").read_bytes()
            != saved.joinpath("FINAL_EVIDENCE_REPORT.md").read_bytes()
        ):
            raise FinalEvidenceViolation("saved final report differs from reproduction")
    return {"decision": decision["decision"], "status": "verified"}


def main(argv: list[str] | None = None) -> int:
    """Write or verify the final evidence report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    repository_root = Path(__file__).resolve().parents[2]
    result = (
        verify_final_evidence(repository_root)
        if args.check
        else write_final_evidence(repository_root)
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
