from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from benchmarks.accountability.gate_evidence import GateEvidenceViolation, validate_gate_evidence

COMMIT = "a" * 40
TAG = "v0.4.0-alpha.1"


def _write_evidence(evidence_dir: Path, *, gate_name: str) -> dict[str, object]:
    artifact = {
        "candidate_commit_sha": COMMIT,
        "gate": gate_name,
        "observed_at_utc": "2026-08-27T12:00:00Z",
        "release_tag": TAG,
        "schema_version": "1",
        "status": "passed",
        "verifier": {
            "identity": "release-verifier@example.test",
            "signature": "signed-evidence-reference",
            "verification_method": "independent-review",
        },
    }
    path = evidence_dir / f"{gate_name}.json"
    path.write_text(json.dumps(artifact, sort_keys=True), encoding="utf-8")
    return {
        "artifact": path.name,
        "candidate_commit_sha": COMMIT,
        "release_tag": TAG,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def test_gate_evidence_requires_a_hashed_tag_bound_artifact(tmp_path: Path) -> None:
    gate_name = "hosted_ci_verified"
    evidence = _write_evidence(tmp_path, gate_name=gate_name)

    result = validate_gate_evidence(
        gate_name,
        {"passed": True, "evidence": evidence},
        evidence_dir=tmp_path,
        candidate_commit_sha=COMMIT,
        release_tag=TAG,
    )

    assert result["gate"] == gate_name
    assert result["candidate_commit_sha"] == COMMIT


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ("tamper", "hash"),
        ("wrong_commit", "candidate commit"),
        ("arbitrary_string", "evidence"),
    ],
)
def test_gate_evidence_fails_closed_on_tampering_or_unbound_claims(
    tmp_path: Path,
    mutation: str,
    message: str,
) -> None:
    gate_name = "hosted_ci_verified"
    evidence = _write_evidence(tmp_path, gate_name=gate_name)
    gate: dict[str, object] = {"passed": True, "evidence": evidence}
    if mutation == "tamper":
        (tmp_path / f"{gate_name}.json").write_text("tampered", encoding="utf-8")
    elif mutation == "wrong_commit":
        gate["evidence"] = {**evidence, "candidate_commit_sha": "b" * 40}
    else:
        gate["evidence"] = "approved"

    with pytest.raises(GateEvidenceViolation, match=message):
        validate_gate_evidence(
            gate_name,
            gate,
            evidence_dir=tmp_path,
            candidate_commit_sha=COMMIT,
            release_tag=TAG,
        )
