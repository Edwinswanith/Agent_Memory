"""Tamper-evident validation for externally produced canary-gate evidence."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_COMMIT = re.compile(r"[0-9a-f]{40}\Z")
_ARTIFACT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\.json\Z")


class GateEvidenceViolation(ValueError):
    """Raised when external operational evidence cannot be trusted."""


def validate_gate_evidence(
    gate_name: str,
    gate: object,
    *,
    evidence_dir: Path,
    candidate_commit_sha: str,
    release_tag: str,
) -> dict[str, Any]:
    """Validate one hashed evidence artifact bound to an immutable release candidate."""

    if not isinstance(gate_name, str) or not gate_name.strip():
        raise GateEvidenceViolation("gate name is invalid")
    if not isinstance(gate, dict) or gate.get("passed") is not True:
        raise GateEvidenceViolation("passed gate is invalid")
    if not _COMMIT.fullmatch(candidate_commit_sha):
        raise GateEvidenceViolation("candidate commit is invalid")
    if not isinstance(release_tag, str) or not re.fullmatch(r"v[0-9A-Za-z._-]+", release_tag):
        raise GateEvidenceViolation("release tag is invalid")
    evidence = gate.get("evidence")
    if not isinstance(evidence, dict):
        raise GateEvidenceViolation("gate evidence must be an object")
    artifact_name = evidence.get("artifact")
    digest = evidence.get("sha256")
    if not isinstance(artifact_name, str) or _ARTIFACT.fullmatch(artifact_name) is None:
        raise GateEvidenceViolation("gate evidence artifact is invalid")
    if not isinstance(digest, str) or _SHA256.fullmatch(digest) is None:
        raise GateEvidenceViolation("gate evidence hash is invalid")
    if evidence.get("candidate_commit_sha") != candidate_commit_sha:
        raise GateEvidenceViolation("gate evidence candidate commit does not match")
    if evidence.get("release_tag") != release_tag:
        raise GateEvidenceViolation("gate evidence release tag does not match")

    resolved_dir = evidence_dir.resolve()
    artifact_path = (resolved_dir / artifact_name).resolve()
    if artifact_path.parent != resolved_dir or not artifact_path.is_file():
        raise GateEvidenceViolation("gate evidence artifact is unavailable")
    if hashlib.sha256(artifact_path.read_bytes()).hexdigest() != digest:
        raise GateEvidenceViolation("gate evidence hash does not match")
    try:
        artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise GateEvidenceViolation("gate evidence artifact is not valid JSON") from error
    if not isinstance(artifact, dict):
        raise GateEvidenceViolation("gate evidence artifact must be an object")
    expected = {
        "candidate_commit_sha": candidate_commit_sha,
        "gate": gate_name,
        "release_tag": release_tag,
        "schema_version": "1",
        "status": "passed",
    }
    for field, value in expected.items():
        if artifact.get(field) != value:
            raise GateEvidenceViolation(f"gate evidence artifact field is invalid: {field}")
    _validate_timestamp(artifact.get("observed_at_utc"))
    verifier = artifact.get("verifier")
    if not isinstance(verifier, dict) or not all(
        isinstance(verifier.get(field), str)
        and verifier[field].strip()
        and not _placeholder(verifier[field])
        for field in ("identity", "signature", "verification_method")
    ):
        raise GateEvidenceViolation("gate evidence verifier is incomplete")
    return artifact


def _validate_timestamp(value: object) -> None:
    if not isinstance(value, str) or not value.endswith("Z"):
        raise GateEvidenceViolation("gate evidence timestamp is invalid")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise GateEvidenceViolation("gate evidence timestamp is invalid") from error
    offset = parsed.utcoffset()
    if parsed.tzinfo is None or offset is None or offset.total_seconds() != 0:
        raise GateEvidenceViolation("gate evidence timestamp must be UTC")


def _placeholder(value: str) -> bool:
    return value.startswith("<") and value.endswith(">")
