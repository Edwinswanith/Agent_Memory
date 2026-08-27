from __future__ import annotations

import json
from pathlib import Path

import pytest
from benchmarks.accountability.external_reproduction import (
    ExternalReproductionViolation,
    validate_external_attestation,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = REPOSITORY_ROOT / "docs" / "releases" / "0.4.0-alpha.1" / "ATTESTATION_TEMPLATE.json"


def _completed_attestation() -> dict[str, object]:
    payload = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    payload.update(
        {
            "candidate_commit_sha": "a" * 40,
            "candidate_tree_sha": "b" * 40,
            "engineer_identity": "External Engineer <engineer@example.test>",
            "status": "passed",
            "terminal_log_sha256": "c" * 64,
            "timestamp_utc": "2026-08-27T05:00:00Z",
        }
    )
    payload["environment"] = {
        "architecture": "arm64",
        "operating_system": "ExampleOS 1",
        "python_runtime": "3.11.9",
    }
    payload["signature"] = {
        "artifact": "external-reproduction.json.asc",
        "identity": "0x0123456789ABCDEF",
        "verification_method": "GPG detached signature",
    }
    return payload


def test_external_attestation_contract_accepts_complete_independent_record(
    tmp_path: Path,
) -> None:
    path = tmp_path / "attestation.json"
    path.write_text(json.dumps(_completed_attestation()), encoding="utf-8")

    result = validate_external_attestation(REPOSITORY_ROOT, path)

    assert result["status"] == "passed"
    assert result["performed_by"] == "independent_engineer"


def test_external_attestation_contract_rejects_template_placeholders(tmp_path: Path) -> None:
    path = tmp_path / "attestation.json"
    path.write_bytes(TEMPLATE.read_bytes())

    with pytest.raises(ExternalReproductionViolation, match="placeholder"):
        validate_external_attestation(REPOSITORY_ROOT, path)
