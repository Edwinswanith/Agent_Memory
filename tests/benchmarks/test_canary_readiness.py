from __future__ import annotations

from pathlib import Path

from benchmarks.accountability.canary_readiness import verify_canary_readiness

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
