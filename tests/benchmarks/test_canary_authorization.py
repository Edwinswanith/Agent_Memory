from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from benchmarks.accountability.canary_authorization import (
    CanaryAuthorizationViolation,
    verify_canary_authorization,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
COMMIT = "c" * 40
TAG = "v0.4.0-alpha.1"
GATES = (
    "hosted_ci_verified",
    "main_branch_protected",
    "observability_ready",
    "on_call_owner_assigned",
    "retention_approved",
    "rollback_drill_passed",
    "signed_release_verified",
)


def _artifact(evidence_dir: Path, gate: str) -> dict[str, str]:
    payload = {
        "candidate_commit_sha": COMMIT,
        "gate": gate,
        "observed_at_utc": "2026-08-27T12:00:00Z",
        "release_tag": TAG,
        "schema_version": "1",
        "status": "passed",
        "verifier": {
            "identity": "independent-verifier@example.test",
            "signature": "signature-reference",
            "verification_method": "recorded-review",
        },
    }
    path = evidence_dir / f"{gate}.json"
    path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
    return {
        "artifact": path.name,
        "candidate_commit_sha": COMMIT,
        "release_tag": TAG,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def _bundle(evidence_dir: Path) -> Path:
    attestation = {
        "candidate_commit_sha": COMMIT,
        "candidate_tree_sha": COMMIT,
        "engineer_identity": "external.engineer@example.test",
        "environment": {
            "architecture": "arm64",
            "operating_system": "test-os",
            "python_runtime": "3.11",
        },
        "maintainer_assistance_required": False,
        "observed_result": {
            "documented_skips": 9,
            "final_decision_before_attestation": "NO_GO",
            "passing_tests": 522,
            "sealed_cases": 120,
            "sealed_runs": 360,
            "successor_evidence_decision": "GO",
        },
        "performed_by": "independent_engineer",
        "reproduction_command": "make external-reproduce",
        "schema_version": "1",
        "sealed_evidence_manifest_sha256": hashlib.sha256(
            (
                REPOSITORY_ROOT
                / "benchmarks"
                / "successor"
                / "results"
                / "sealed-evidence-manifest.json"
            ).read_bytes()
        ).hexdigest(),
        "signature": {
            "artifact": "external-signature-reference",
            "identity": "external.engineer@example.test",
            "verification_method": "test-review",
        },
        "status": "passed",
        "terminal_log_sha256": "d" * 64,
        "timestamp_utc": "2026-08-27T12:00:00Z",
        "unexpected_differences": [],
    }
    attestation_path = evidence_dir / "external-reproduction-attestation.json"
    attestation_path.write_text(json.dumps(attestation, sort_keys=True), encoding="utf-8")
    payload = {
        "candidate_commit_sha": COMMIT,
        "gates": {
            gate: {"passed": True, "evidence": _artifact(evidence_dir, gate)} for gate in GATES
        },
        "issued_at_utc": "2026-08-27T13:00:00Z",
        "external_reproduction_attestation": {
            "artifact": attestation_path.name,
            "sha256": hashlib.sha256(attestation_path.read_bytes()).hexdigest(),
        },
        "release_tag": TAG,
        "schema_version": "1",
        "verifier": {
            "identity": "release-authorizer@example.test",
            "signature": "authorization-signature-reference",
            "verification_method": "independent-review",
        },
    }
    path = evidence_dir / "canary-authorization.json"
    path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
    return path


def test_canary_authorization_rejects_missing_or_incomplete_bundle(tmp_path: Path) -> None:
    with pytest.raises(CanaryAuthorizationViolation, match="cannot load"):
        verify_canary_authorization(REPOSITORY_ROOT, tmp_path / "missing.json")

    bundle = _bundle(tmp_path)
    payload = json.loads(bundle.read_text(encoding="utf-8"))
    del payload["gates"]["rollback_drill_passed"]
    bundle.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(CanaryAuthorizationViolation, match="gate set"):
        verify_canary_authorization(REPOSITORY_ROOT, bundle)


def test_canary_authorization_accepts_hashed_gate_bundle_without_mutating_release_decision(
    tmp_path: Path,
) -> None:
    bundle = _bundle(tmp_path)

    decision = verify_canary_authorization(REPOSITORY_ROOT, bundle)

    assert decision == {
        "candidate_commit_sha": COMMIT,
        "decision": "GO",
        "release_tag": TAG,
        "runtime_controls_verified": True,
        "traffic_percent": 5,
    }
