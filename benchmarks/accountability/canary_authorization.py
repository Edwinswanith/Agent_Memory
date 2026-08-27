"""Post-release canary authorization from immutable code and external evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from benchmarks.accountability.canary_readiness import verify_canary_readiness
from benchmarks.accountability.external_reproduction import (
    ExternalReproductionViolation,
    validate_external_attestation,
)
from benchmarks.accountability.final_gate import build_final_decision
from benchmarks.accountability.gate_evidence import GateEvidenceViolation, validate_gate_evidence

_COMMIT = re.compile(r"[0-9a-f]{40}\Z")
_ARTIFACT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\.json\Z")
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_EXTERNAL_BLOCKERS = frozenset(
    {
        "external_engineer_reproduction_missing",
        "external_engineer_reproduction_invalid",
        "hosted_ci_verified",
        "main_branch_protected",
        "observability_ready",
        "on_call_owner_assigned",
        "retention_approved",
        "rollback_drill_passed",
        "signed_release_verified",
    }
)
_GATES = frozenset(
    {
        "hosted_ci_verified",
        "main_branch_protected",
        "observability_ready",
        "on_call_owner_assigned",
        "retention_approved",
        "rollback_drill_passed",
        "signed_release_verified",
    }
)


class CanaryAuthorizationViolation(ValueError):
    """Raised when post-release evidence cannot authorize canary traffic."""


def verify_canary_authorization(repository_root: Path, bundle_path: Path) -> dict[str, object]:
    """Authorize only a tagged candidate whose code qualification has no non-external blockers."""

    bundle = _load_bundle(bundle_path)
    commit = bundle.get("candidate_commit_sha")
    tag = bundle.get("release_tag")
    if not isinstance(commit, str) or _COMMIT.fullmatch(commit) is None:
        raise CanaryAuthorizationViolation("candidate commit is invalid")
    if not isinstance(tag, str) or re.fullmatch(r"v[0-9A-Za-z._-]+", tag) is None:
        raise CanaryAuthorizationViolation("release tag is invalid")
    _validate_bundle_identity(bundle)
    gates = bundle.get("gates")
    if not isinstance(gates, dict) or set(gates) != _GATES:
        raise CanaryAuthorizationViolation("authorization gate set is invalid")
    evidence_dir = bundle_path.resolve().parent
    for gate_name, gate in gates.items():
        try:
            validate_gate_evidence(
                gate_name,
                gate,
                evidence_dir=evidence_dir,
                candidate_commit_sha=commit,
                release_tag=tag,
            )
        except GateEvidenceViolation as error:
            raise CanaryAuthorizationViolation(
                f"authorization gate evidence is invalid: {gate_name}"
            ) from error
    attestation_path = _bound_artifact(
        bundle.get("external_reproduction_attestation"), evidence_dir
    )
    try:
        attestation = validate_external_attestation(repository_root, attestation_path)
    except ExternalReproductionViolation as error:
        raise CanaryAuthorizationViolation(
            "external reproduction attestation is invalid"
        ) from error
    if attestation["candidate_commit_sha"] != commit:
        raise CanaryAuthorizationViolation("external reproduction candidate commit does not match")

    qualification = build_final_decision(repository_root)
    unexpected = set(qualification["blocking_gates"]) - _EXTERNAL_BLOCKERS
    if unexpected:
        raise CanaryAuthorizationViolation("immutable candidate has unresolved qualification gates")
    readiness = verify_canary_readiness(repository_root)
    if not readiness["runtime_controls_verified"] or not readiness["local_preflight_verified"]:
        raise CanaryAuthorizationViolation("immutable candidate runtime controls are not verified")
    return {
        "candidate_commit_sha": commit,
        "decision": "GO",
        "release_tag": tag,
        "runtime_controls_verified": True,
        "traffic_percent": readiness["traffic_percent"],
    }


def _load_bundle(bundle_path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(bundle_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise CanaryAuthorizationViolation("cannot load canary authorization bundle") from error
    if not isinstance(payload, dict) or payload.get("schema_version") != "1":
        raise CanaryAuthorizationViolation("canary authorization bundle is invalid")
    return payload


def _validate_bundle_identity(bundle: dict[str, Any]) -> None:
    issued = bundle.get("issued_at_utc")
    if not isinstance(issued, str) or not issued.endswith("Z"):
        raise CanaryAuthorizationViolation("authorization timestamp is invalid")
    try:
        parsed = datetime.fromisoformat(issued.replace("Z", "+00:00"))
    except ValueError as error:
        raise CanaryAuthorizationViolation("authorization timestamp is invalid") from error
    if parsed.utcoffset() is None or parsed.utcoffset().total_seconds() != 0:
        raise CanaryAuthorizationViolation("authorization timestamp must be UTC")
    verifier = bundle.get("verifier")
    if not isinstance(verifier, dict) or not all(
        isinstance(verifier.get(field), str)
        and verifier[field].strip()
        and not verifier[field].startswith("<")
        for field in ("identity", "signature", "verification_method")
    ):
        raise CanaryAuthorizationViolation("authorization verifier is incomplete")


def _bound_artifact(reference: object, evidence_dir: Path) -> Path:
    if not isinstance(reference, dict):
        raise CanaryAuthorizationViolation("external reproduction attestation reference is invalid")
    artifact = reference.get("artifact")
    digest = reference.get("sha256")
    if not isinstance(artifact, str) or _ARTIFACT.fullmatch(artifact) is None:
        raise CanaryAuthorizationViolation("external reproduction attestation artifact is invalid")
    if not isinstance(digest, str) or _SHA256.fullmatch(digest) is None:
        raise CanaryAuthorizationViolation("external reproduction attestation hash is invalid")
    path = (evidence_dir / artifact).resolve()
    if path.parent != evidence_dir.resolve() or not path.is_file():
        raise CanaryAuthorizationViolation("external reproduction attestation is unavailable")
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise CanaryAuthorizationViolation("external reproduction attestation hash does not match")
    return path


def main() -> None:
    """Check a post-tag authorization bundle without modifying repository evidence."""

    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", required=True, type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    print(json.dumps(verify_canary_authorization(root, args.bundle), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
