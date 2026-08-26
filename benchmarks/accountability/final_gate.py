"""Build and verify the fail-closed successor evidence decision."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any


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
    safety = _load(safety_path)
    regression = _load(regression_path)
    analysis = _load(analysis_path)
    current_decision = _load(current_decision_path)
    policy = _load(policy_path)
    smoke = _load(smoke_path)

    arms = analysis["arms"]
    contrast = analysis["contrasts"]["agent_context_engine_vs_rolling_summary"]
    temporal = analysis["families"]["temporal"]
    successor_result = accountability / "hardening" / "final-paired-results.json"
    external_attestation = accountability / "external-reproduction-attestation.json"
    blockers: list[str] = []
    if not successor_result.is_file():
        blockers.extend(
            (
                "successor_sealed_paired_evidence_missing",
                "statistically_defensible_value_gate_not_demonstrated",
                "provider_cost_per_success_gate_not_demonstrated",
            )
        )
    else:
        blockers.extend(
            (
                "successor_sealed_paired_evidence_unverified",
                "statistically_defensible_value_gate_not_demonstrated",
                "provider_cost_per_success_gate_not_demonstrated",
            )
        )
    if not external_attestation.is_file():
        blockers.append("external_engineer_reproduction_missing")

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
    return {
        "blocking_gates": sorted(blockers),
        "decision": "NO_GO" if blockers else "GO",
        "eligible_for_live_canary": not blockers,
        "evidence_sha256": {
            "current_regression_analysis": _sha256(analysis_path),
            "current_regression_decision": _sha256(current_decision_path),
            "provider_smoke": _sha256(smoke_path),
            "regression_manifest": _sha256(regression_path),
            "successor_policy": _sha256(policy_path),
            "successor_safety": _sha256(safety_path),
        },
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
    gain_percent = regression["agent_context_engine_vs_rolling_summary_gain"] * 100
    mcnemar_p = regression["agent_context_engine_vs_rolling_summary_mcnemar_p"]
    cost_ratio = regression["agent_context_engine_cost_per_success_ratio_vs_rolling_summary"]
    return "\n".join(
        (
            "# Agent Context Engine final evidence report",
            "",
            "**Decision: NO GO.** The successor is not eligible for a live canary yet.",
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
            "## Blocking evidence",
            "",
            "- The new sealed-final paired task run is incomplete under the successor policy.",
            "- The >=3-point task-success gate with paired 95% lower bound above zero is unmet.",
            "- The <=1.10 cost-per-success ratio is not demonstrated on successor sealed evidence.",
            "- External engineer reproduction is still missing.",
            "",
            "The correct compromise is safety enforcement without promotion. Run the frozen",
            "successor evaluation and obtain independent reproduction before reconsidering canary.",
            "",
        )
    )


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
