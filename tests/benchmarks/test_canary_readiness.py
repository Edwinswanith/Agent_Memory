from __future__ import annotations

import json
from pathlib import Path

import pytest
from benchmarks.accountability.canary_readiness import (
    CanaryReadinessViolation,
    verify_canary_readiness,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_saved_canary_readiness_is_fail_closed_on_real_external_gates() -> None:
    report = verify_canary_readiness(REPOSITORY_ROOT)

    assert report["runtime_controls_verified"] is True
    assert report["local_preflight_verified"] is True
    assert report["traffic_percent"] == 5
    assert set(report["blocking_gates"]) == {
        "hosted_ci_verified",
        "main_branch_protected",
        "observability_ready",
        "on_call_owner_assigned",
        "retention_approved",
        "rollback_drill_passed",
        "signed_release_verified",
    }


def test_unpassed_gate_cannot_claim_evidence(tmp_path: Path) -> None:
    source = REPOSITORY_ROOT / "benchmarks" / "accountability" / "canary-readiness.json"
    payload = json.loads(source.read_text(encoding="utf-8"))
    payload["external_gates"]["hosted_ci_verified"]["evidence"] = "approved"
    candidate = tmp_path / "canary-readiness.json"
    candidate.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(CanaryReadinessViolation, match="unpassed canary gate has evidence"):
        verify_canary_readiness(REPOSITORY_ROOT, readiness_path=candidate)
