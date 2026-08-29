"""Validate the frozen regression evidence and prospective evaluation policy."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


class ContractViolation(ValueError):
    """Raised when an accountability artifact violates its frozen contract."""


def _load_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractViolation(f"cannot load contract artifact {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ContractViolation(f"contract artifact must contain a JSON object: {path}")
    return value


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as artifact:
            for chunk in iter(lambda: artifact.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise ContractViolation(f"cannot hash registered artifact {path}: {exc}") from exc
    return digest.hexdigest()


def load_evaluation_contract(path: Path) -> dict[str, Any]:
    """Load and validate the prospective evaluation contract."""
    contract = _load_object(path)
    split_names = [split.get("name") for split in contract.get("splits", [])]
    if split_names != ["training", "development", "sealed_final"]:
        raise ContractViolation("evaluation contract must define ordered disjoint split roles")
    sealed = contract["splits"][-1]
    if (
        sealed.get("may_tune_on_outcomes") is not False
        or sealed.get("oracle_access") != "scorer_only"
    ):
        raise ContractViolation("sealed_final outcomes must be inaccessible for tuning")
    if contract.get("current_suite_role") != "regression_only":
        raise ContractViolation("current suite must remain regression_only")
    return contract


def load_promotion_policy(path: Path) -> dict[str, Any]:
    """Load and validate the pre-registered successor promotion policy."""
    policy = _load_object(path)
    if policy.get("registered_before_sealed_final_unblinding") is not True:
        raise ContractViolation("successor policy must be registered before sealed unblinding")
    if policy.get("primary_baseline") != "rolling_summary":
        raise ContractViolation("rolling_summary must be the primary baseline")
    return policy


def _resolve_registered_file(repository_root: Path, relative_path: str) -> Path:
    candidate = Path(relative_path)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ContractViolation(f"registered paths must be repository-relative: {relative_path}")
    resolved_root = repository_root.resolve()
    resolved_candidate = (repository_root / candidate).resolve()
    if not resolved_candidate.is_relative_to(resolved_root):
        raise ContractViolation(f"registered paths must be repository-relative: {relative_path}")
    return resolved_candidate


def verify_accountability_contract(repository_root: Path) -> dict[str, Any]:
    """Fail closed if policy metadata or frozen regression evidence has drifted."""
    root = repository_root.resolve()
    accountability_root = root / "benchmarks" / "accountability"
    load_evaluation_contract(accountability_root / "evaluation-contract.json")
    load_promotion_policy(accountability_root / "promotion-policy-v2.json")
    manifest = _load_object(accountability_root / "regression-manifest.json")
    if manifest.get("classification") != "regression_only":
        raise ContractViolation("published evidence must be classified as regression_only")
    if manifest.get("held_out_cases") != 160:
        raise ContractViolation("frozen regression suite must contain exactly 160 held-out cases")

    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise ContractViolation("regression manifest must register evidence files")
    for relative_path, metadata in files.items():
        if not isinstance(relative_path, str) or not isinstance(metadata, dict):
            raise ContractViolation("regression manifest entries must map paths to metadata")
        path = _resolve_registered_file(root, relative_path)
        expected = metadata.get("sha256")
        if not isinstance(expected, str) or len(expected) != 64:
            raise ContractViolation(f"invalid registered sha256 for {relative_path}")
        actual = _sha256(path)
        if actual != expected:
            raise ContractViolation(
                f"sha256 mismatch for {relative_path}: expected {expected}, got {actual}"
            )

    return {
        "regression_suite": {
            "classification": manifest["classification"],
            "held_out_cases": manifest["held_out_cases"],
        },
        "status": "verified",
        "verified_files": len(files),
    }


def main(argv: list[str] | None = None) -> int:
    """Run the accountability verifier from the repository root."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify artifacts without changes")
    parser.parse_args(argv)
    repository_root = Path(__file__).resolve().parents[2]
    report = verify_accountability_contract(repository_root)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
