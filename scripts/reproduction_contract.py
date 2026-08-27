"""Verify the hash-bound independent reproduction handoff."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


class ReproductionContractError(ValueError):
    """Raised when the reproduction handoff no longer matches saved evidence."""


def _load(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ReproductionContractError(f"cannot load reproduction artifact: {path}") from error
    if not isinstance(payload, dict):
        raise ReproductionContractError(f"reproduction artifact must be an object: {path}")
    return payload


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_reproduction_contract(repository_root: Path) -> dict[str, Any]:
    """Bind the handoff to exact sealed evidence without claiming outside reproduction."""

    release_root = repository_root / "docs" / "releases" / "0.4.0-alpha.1"
    expectations = _load(release_root / "REPRODUCTION_EXPECTATIONS.json")
    if expectations.get("schema_version") != "1":
        raise ReproductionContractError("unsupported reproduction expectations")
    files = expectations.get("files")
    if not isinstance(files, dict) or not files:
        raise ReproductionContractError("reproduction expectations have no files")
    for relative, expected_hash in files.items():
        path = repository_root / str(relative)
        if not path.is_file() or _sha256(path) != expected_hash:
            raise ReproductionContractError(f"reproduction artifact hash mismatch: {relative}")
    successor = _load(repository_root / "benchmarks" / "successor" / "promotion" / "decision.json")
    capture_manifest = _load(
        repository_root / "benchmarks" / "successor" / "results" / "sealed-capture-manifest.json"
    )
    final = _load(repository_root / "benchmarks" / "accountability" / "final" / "decision.json")
    observed = {
        "capture_sha256": capture_manifest.get("capture_sha256"),
        "documented_skips": expectations.get("documented_skips"),
        "final_decision_before_external_attestation": final.get("decision"),
        "passing_tests": expectations.get("passing_tests"),
        "status": "verified",
        "successor_decision": successor.get("decision"),
    }
    expected_observed = {
        "capture_sha256": expectations.get("capture_sha256"),
        "documented_skips": 3,
        "final_decision_before_external_attestation": "NO_GO",
        "passing_tests": 508,
        "status": "verified",
        "successor_decision": "GO",
    }
    if observed != expected_observed:
        raise ReproductionContractError("reproduction semantic expectations drifted")
    return observed


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    report = verify_reproduction_contract(root)
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
