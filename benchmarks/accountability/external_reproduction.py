"""Validation contract for an independently completed reproduction attestation."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any


class ExternalReproductionViolation(ValueError):
    """Raised when an external reproduction record is incomplete or inconsistent."""


def _contains_placeholder(value: object) -> bool:
    if isinstance(value, str):
        return value.startswith("<") and value.endswith(">")
    if isinstance(value, dict):
        return any(_contains_placeholder(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_placeholder(item) for item in value)
    return False


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_external_attestation(
    repository_root: Path,
    attestation_path: Path,
) -> dict[str, Any]:
    """Validate the record shape and evidence binding after human signature verification."""

    try:
        payload = json.loads(attestation_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ExternalReproductionViolation("cannot load external attestation") from error
    if not isinstance(payload, dict):
        raise ExternalReproductionViolation("external attestation must be an object")
    if _contains_placeholder(payload):
        raise ExternalReproductionViolation("external attestation contains a template placeholder")
    evidence_manifest = (
        repository_root / "benchmarks" / "successor" / "results" / "sealed-evidence-manifest.json"
    )
    expected = {
        "maintainer_assistance_required": False,
        "performed_by": "independent_engineer",
        "reproduction_command": "make external-reproduce",
        "schema_version": "1",
        "sealed_evidence_manifest_sha256": _sha256(evidence_manifest),
        "status": "passed",
        "unexpected_differences": [],
    }
    for field, expected_value in expected.items():
        if payload.get(field) != expected_value:
            raise ExternalReproductionViolation(f"external attestation field is invalid: {field}")
    for field, length in (("candidate_commit_sha", 40), ("candidate_tree_sha", 40)):
        value = payload.get(field)
        if not isinstance(value, str) or re.fullmatch(rf"[0-9a-f]{{{length}}}", value) is None:
            raise ExternalReproductionViolation(f"external attestation hash is invalid: {field}")
    terminal_hash = payload.get("terminal_log_sha256")
    if not isinstance(terminal_hash, str) or re.fullmatch(r"[0-9a-f]{64}", terminal_hash) is None:
        raise ExternalReproductionViolation("external attestation terminal log hash is invalid")
    identity = payload.get("engineer_identity")
    if not isinstance(identity, str) or len(identity.strip()) < 5:
        raise ExternalReproductionViolation("external engineer identity is missing")
    environment = payload.get("environment")
    signature = payload.get("signature")
    if not isinstance(environment, dict) or not all(
        isinstance(environment.get(field), str) and environment[field].strip()
        for field in ("architecture", "operating_system", "python_runtime")
    ):
        raise ExternalReproductionViolation("external environment is incomplete")
    if not isinstance(signature, dict) or not all(
        isinstance(signature.get(field), str) and signature[field].strip()
        for field in ("artifact", "identity", "verification_method")
    ):
        raise ExternalReproductionViolation("external signature record is incomplete")
    observed = payload.get("observed_result")
    if observed != {
        "documented_skips": 3,
        "final_decision_before_attestation": "NO_GO",
        "passing_tests": 508,
        "sealed_cases": 120,
        "sealed_runs": 360,
        "successor_evidence_decision": "GO",
    }:
        raise ExternalReproductionViolation("external observed result does not match the contract")
    timestamp = payload.get("timestamp_utc")
    try:
        parsed = datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
    except ValueError as error:
        raise ExternalReproductionViolation("external attestation timestamp is invalid") from error
    if parsed.tzinfo is None:
        raise ExternalReproductionViolation("external attestation timestamp must include UTC")
    return payload
