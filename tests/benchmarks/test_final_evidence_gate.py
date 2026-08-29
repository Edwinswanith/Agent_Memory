from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from benchmarks.accountability.final_gate import (
    FinalEvidenceViolation,
    build_final_decision,
    render_final_report,
    verify_final_evidence,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
ACCOUNTABILITY_ROOT = REPOSITORY_ROOT / "benchmarks" / "accountability"


def test_final_gate_accepts_successor_value_evidence_but_requires_external_reproduction() -> None:
    decision = build_final_decision(REPOSITORY_ROOT)

    assert decision["decision"] == "NO_GO"
    assert decision["eligible_for_live_canary"] is False
    assert decision["safety"]["policy_gates_passed"] is True
    assert decision["safety"]["evaluated_cases"] == 1_500
    assert set(decision["blocking_gates"]) == {
        "external_engineer_reproduction_missing",
        "hosted_ci_verified",
        "main_branch_protected",
        "observability_ready",
        "on_call_owner_assigned",
        "retention_approved",
        "rollback_drill_passed",
        "signed_release_verified",
    }
    assert decision["successor_evidence"]["evidence_decision"] == "GO"
    assert decision["successor_evidence"]["cases"] == 120
    assert decision["successor_evidence"]["task_success"] == {
        "agent_context_engine": 120,
        "no_memory": 20,
        "rolling_summary": 80,
    }
    assert decision["successor_evidence"]["cost_per_success_ratio"] < 1
    assert decision["canary_readiness"]["runtime_controls_verified"] is True
    assert decision["canary_readiness"]["local_preflight_verified"] is True
    assert decision["canary_readiness"]["traffic_percent"] == 5


def test_regression_metrics_are_reported_but_never_used_for_successor_promotion() -> None:
    decision = build_final_decision(REPOSITORY_ROOT)
    regression = decision["regression_evidence"]

    assert regression["classification"] == "regression_only"
    assert regression["cases"] == 160
    assert regression["task_success"] == {
        "agent_context_engine": {"rate": 0.875, "successes": 140},
        "no_memory": {"rate": 0.125, "successes": 20},
        "rolling_summary": {"rate": 0.86875, "successes": 139},
    }
    assert regression["agent_context_engine_vs_rolling_summary_gain"] == 0.00625
    assert regression["agent_context_engine_vs_rolling_summary_mcnemar_p"] == 1.0
    assert regression["temporal_successes"] == {
        "agent_context_engine": 0,
        "rolling_summary": 0,
    }


def test_provider_smoke_is_explicitly_noncomparative() -> None:
    decision = build_final_decision(REPOSITORY_ROOT)

    assert decision["provider_smoke"]["classification"] == "connectivity_only_non_comparative"
    assert decision["provider_smoke"]["complete"] is True
    assert decision["provider_smoke"]["cases"] == 2
    assert decision["provider_smoke"]["runs"] == 6


def test_final_report_is_concise_and_names_completed_and_blocking_evidence() -> None:
    report = render_final_report(build_final_decision(REPOSITORY_ROOT))

    assert "**Decision: NO GO.**" in report
    assert "1,500" in report
    assert "827,871" in report
    assert "140/160" in report
    assert "139/160" in report
    assert "regression-only" in report
    assert "External engineer reproduction" in report
    assert "120/120" in report
    assert "80/120" in report
    assert "Evidence promotion gate: GO" in report
    assert "Runtime canary controls are implemented and verified" in report
    assert "PostgreSQL backend" in report
    assert "hosted_ci_verified" in report
    assert len(report.splitlines()) < 100


def test_final_evidence_is_byte_reproducible() -> None:
    report = verify_final_evidence(REPOSITORY_ROOT)

    assert report == {"decision": "NO_GO", "status": "verified"}


def test_final_verifier_rejects_saved_decision_drift(tmp_path: Path) -> None:
    decision_path = ACCOUNTABILITY_ROOT / "final" / "decision.json"
    report_path = ACCOUNTABILITY_ROOT / "final" / "FINAL_EVIDENCE_REPORT.md"
    target = tmp_path / "repository" / "benchmarks" / "accountability" / "final"
    target.mkdir(parents=True)
    target.joinpath("decision.json").write_bytes(decision_path.read_bytes())
    target.joinpath("FINAL_EVIDENCE_REPORT.md").write_bytes(report_path.read_bytes())
    changed = json.loads(target.joinpath("decision.json").read_text(encoding="utf-8"))
    changed["decision"] = "GO"
    target.joinpath("decision.json").write_text(json.dumps(changed), encoding="utf-8")

    with pytest.raises(FinalEvidenceViolation, match="saved final decision differs"):
        verify_final_evidence(tmp_path / "repository", source_root=REPOSITORY_ROOT)


def test_final_gate_rejects_successor_analysis_not_bound_by_evidence_manifest(
    tmp_path: Path,
) -> None:
    repository = tmp_path / "repository"
    benchmark_root = repository / "benchmarks"
    benchmark_root.mkdir(parents=True)
    for directory in ("accountability", "paired", "successor"):
        shutil.copytree(REPOSITORY_ROOT / "benchmarks" / directory, benchmark_root / directory)
    analysis_path = benchmark_root / "successor" / "analysis" / "sealed.json"
    analysis = json.loads(analysis_path.read_text(encoding="utf-8"))
    analysis["arms"]["agent_context_engine"]["task_success"]["successes"] = 0
    analysis_path.write_text(json.dumps(analysis), encoding="utf-8")

    decision = build_final_decision(repository)

    assert decision["decision"] == "NO_GO"
    assert "successor_sealed_paired_evidence_unverified" in decision["blocking_gates"]
