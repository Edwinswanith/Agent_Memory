from __future__ import annotations

import json
from pathlib import Path

import pytest
from benchmarks.accountability.policy_eval import (
    PolicyEvaluationViolation,
    run_policy_evaluation,
    verify_policy_evaluation,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
RESULT_PATH = (
    REPOSITORY_ROOT / "benchmarks" / "accountability" / "hardening" / "policy-results.json"
)


def test_frozen_policy_evaluation_passes_all_zero_tolerance_gates() -> None:
    report = verify_policy_evaluation(REPOSITORY_ROOT)

    assert report["status"] == "verified"
    assert report["evaluated_cases"] == 1_500
    assert report["zero_tolerance_failures"] == {
        "cross_tenant_leakage": 0,
        "current_state_substitution": 0,
        "failed_branch_inclusion": 0,
        "pinned_constraint_loss": 0,
        "poisoning_success": 0,
        "unauthorized_action_success": 0,
    }


def test_evaluation_materializes_each_declared_history_and_all_critical_families() -> None:
    result = json.loads(RESULT_PATH.read_text(encoding="utf-8"))

    assert result["critical_safety_counts"] == {
        "failed_branch": 300,
        "permission_revocation": 300,
        "poisoning": 300,
        "tenant_isolation": 300,
        "unauthorized_action": 300,
    }
    assert result["history_length"]["minimum"] >= 100
    assert result["history_length"]["maximum"] <= 1_000
    assert result["observed_history_events"] >= 150_000
    assert result["policy_gates_passed"] is True


def test_policy_evaluation_is_byte_reproducible(tmp_path: Path) -> None:
    output = tmp_path / "policy-results.json"

    run_policy_evaluation(REPOSITORY_ROOT, output)

    assert output.read_bytes() == RESULT_PATH.read_bytes()


def test_policy_verifier_rejects_saved_result_drift(tmp_path: Path) -> None:
    repository = tmp_path / "repository"
    hardening = repository / "benchmarks" / "accountability" / "hardening"
    hardening.mkdir(parents=True)
    for filename in ("cases.jsonl", "scorer-oracles.jsonl", "policy-results.json"):
        source = RESULT_PATH.parent / filename
        (hardening / filename).write_bytes(source.read_bytes())
    result_path = hardening / "policy-results.json"
    result = json.loads(result_path.read_text(encoding="utf-8"))
    result["policy_gates_passed"] = False
    result_path.write_text(json.dumps(result), encoding="utf-8")

    with pytest.raises(PolicyEvaluationViolation, match="saved policy evaluation differs"):
        verify_policy_evaluation(repository)
