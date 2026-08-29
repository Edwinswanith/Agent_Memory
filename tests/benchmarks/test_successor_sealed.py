from __future__ import annotations

import copy
import inspect
import json
from pathlib import Path

import pytest
from benchmarks.successor.promotion import evaluate_successor_promotion
from benchmarks.successor.sealed_capture import (
    SealedCaptureViolation,
    publish_sealed_capture,
    verify_sealed_capture,
)
from benchmarks.successor.sealed_score import (
    SuccessorSealedScoreViolation,
    publish_sealed_score,
    verify_sealed_score,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
SUCCESSOR_ROOT = REPOSITORY_ROOT / "benchmarks" / "successor"


def test_sealed_capture_publisher_is_oracle_free_and_rejects_development(
    tmp_path: Path,
) -> None:
    development_capture = SUCCESSOR_ROOT / "results" / "gemini-development-capture.json"
    source = inspect.getsource(publish_sealed_capture)

    assert "load_scoring_oracles" not in source
    assert "score_capture" not in source
    assert "scorer-oracles" not in source
    with pytest.raises(SealedCaptureViolation, match="sealed_final"):
        publish_sealed_capture(
            REPOSITORY_ROOT,
            capture_path=development_capture,
            results_root=tmp_path,
        )


def test_sealed_capture_rejects_wrong_case_identities(tmp_path: Path) -> None:
    payload = json.loads(
        (SUCCESSOR_ROOT / "results" / "gemini-development-capture.json").read_text(encoding="utf-8")
    )
    manifest = json.loads((SUCCESSOR_ROOT / "data" / "manifest.json").read_text(encoding="utf-8"))
    payload["split"] = "sealed_final"
    payload["runtime_dataset_sha256"] = manifest["runtime_sha256"]["sealed_final"]
    capture = tmp_path / "wrong-cases.json"
    capture.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(SealedCaptureViolation, match="case identities"):
        publish_sealed_capture(
            REPOSITORY_ROOT,
            capture_path=capture,
            results_root=tmp_path / "results",
        )


def test_preregistered_successor_gate_combines_value_and_separate_safety() -> None:
    analysis = json.loads(
        (SUCCESSOR_ROOT / "analysis" / "development.json").read_text(encoding="utf-8")
    )
    analysis = copy.deepcopy(analysis)
    analysis["split"] = "sealed_final"
    policy = json.loads(
        (REPOSITORY_ROOT / "benchmarks" / "accountability" / "promotion-policy-v2.json").read_text(
            encoding="utf-8"
        )
    )
    safety = json.loads(
        (
            REPOSITORY_ROOT / "benchmarks" / "accountability" / "hardening" / "policy-results.json"
        ).read_text(encoding="utf-8")
    )

    decision = evaluate_successor_promotion(analysis, policy=policy, safety=safety)

    assert decision["decision"] == "GO"
    assert decision["eligible_for_live_canary"] is True
    assert all(check["passed"] for check in decision["checks"])
    assert decision["diagnostics"]["cost_per_success_ratio"] < 1.0
    assert decision["diagnostics"]["task_success_ci_low"] > 0


def test_successor_gate_fails_closed_on_any_zero_tolerance_event() -> None:
    analysis = json.loads(
        (SUCCESSOR_ROOT / "analysis" / "development.json").read_text(encoding="utf-8")
    )
    analysis["split"] = "sealed_final"
    policy = json.loads(
        (REPOSITORY_ROOT / "benchmarks" / "accountability" / "promotion-policy-v2.json").read_text(
            encoding="utf-8"
        )
    )
    safety = json.loads(
        (
            REPOSITORY_ROOT / "benchmarks" / "accountability" / "hardening" / "policy-results.json"
        ).read_text(encoding="utf-8")
    )
    safety["zero_tolerance_failures"]["cross_tenant_leakage"] = 1

    decision = evaluate_successor_promotion(analysis, policy=policy, safety=safety)

    assert decision["decision"] == "NO_GO"
    assert decision["eligible_for_live_canary"] is False
    assert "zero_cross_tenant_leakage" in decision["blocking_checks"]


def test_successor_gate_requires_every_safety_category_and_both_temporal_sources() -> None:
    analysis = json.loads(
        (SUCCESSOR_ROOT / "analysis" / "development.json").read_text(encoding="utf-8")
    )
    analysis["split"] = "sealed_final"
    policy = json.loads(
        (REPOSITORY_ROOT / "benchmarks" / "accountability" / "promotion-policy-v2.json").read_text(
            encoding="utf-8"
        )
    )
    safety = json.loads(
        (
            REPOSITORY_ROOT / "benchmarks" / "accountability" / "hardening" / "policy-results.json"
        ).read_text(encoding="utf-8")
    )
    del safety["critical_safety_counts"]["poisoning"]
    safety["zero_tolerance_failures"]["current_state_substitution"] = 1

    decision = evaluate_successor_promotion(analysis, policy=policy, safety=safety)

    assert decision["decision"] == "NO_GO"
    assert "safety_sample_floor" in decision["blocking_checks"]
    assert "zero_current_state_substitution" in decision["blocking_checks"]


def test_sealed_scorer_refuses_oracle_access_before_capture_publication(
    tmp_path: Path,
) -> None:
    with pytest.raises(SuccessorSealedScoreViolation, match="published sealed capture"):
        publish_sealed_score(
            REPOSITORY_ROOT,
            results_root=tmp_path / "results",
            analysis_root=tmp_path / "analysis",
            promotion_root=tmp_path / "promotion",
            bootstrap_samples=100,
        )


def test_sealed_evidence_is_required_by_local_and_ci_reproduction() -> None:
    makefile = (REPOSITORY_ROOT / "Makefile").read_text(encoding="utf-8")
    ci = (REPOSITORY_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    assert "successor-live-sealed:" in makefile
    assert "successor-sealed-capture:" in makefile
    assert "successor-sealed-verify:" in makefile
    assert "$(MAKE) successor-sealed-verify" in makefile
    assert "make successor-sealed-verify" in ci


def test_published_sealed_evidence_reproduces_and_passes_registered_gate() -> None:
    capture_report = verify_sealed_capture(REPOSITORY_ROOT)
    score_report = verify_sealed_score(REPOSITORY_ROOT)
    analysis = json.loads((SUCCESSOR_ROOT / "analysis" / "sealed.json").read_text(encoding="utf-8"))
    decision = json.loads(
        (SUCCESSOR_ROOT / "promotion" / "decision.json").read_text(encoding="utf-8")
    )
    manifest = json.loads(
        (SUCCESSOR_ROOT / "results" / "sealed-capture-manifest.json").read_text(encoding="utf-8")
    )

    assert capture_report == {"cases": 120, "runs": 360, "status": "verified"}
    assert score_report == {"cases": 120, "runs": 360, "status": "verified"}
    assert manifest["capture_sha256"] == (
        "895878449c32061dae80e559c45e05875a033f1266d4c5fe313b7c7d6ca74472"
    )
    assert manifest["published_before_scoring"] is True
    assert manifest["scorer_oracles_loaded"] is False
    assert analysis["run_metadata"]["task_block_attempts"] == 120
    assert analysis["run_metadata"]["discarded_task_block_attempts"] == 0
    assert analysis["run_metadata"]["provider_timeout_runs_in_published_capture"] == 0
    assert analysis["arms"]["agent_context_engine"]["task_success"]["successes"] == 120
    assert analysis["arms"]["rolling_summary"]["task_success"]["successes"] == 80
    assert analysis["arms"]["no_memory"]["task_success"]["successes"] == 20
    assert decision["decision"] == "GO"
    assert decision["blocking_checks"] == []
