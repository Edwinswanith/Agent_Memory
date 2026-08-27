"""Oracle-free publication boundary for the sealed successor capture."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from benchmarks.successor.config import (
    load_successor_config,
    verify_successor_runtime_config,
)
from benchmarks.successor.dataset import load_runtime_cases
from benchmarks.successor.live import _validated_capture_checkpoint


class SealedCaptureViolation(RuntimeError):
    """Raised when sealed evidence is incomplete, mutable, or control-drifted."""


def _sha256_content(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()


def _json_content(payload: dict[str, Any]) -> str:
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _validated_sealed_content(repository_root: Path, capture_path: Path) -> str:
    try:
        payload = json.loads(capture_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SealedCaptureViolation("sealed capture cannot be read") from error
    try:
        runs = _validated_capture_checkpoint(payload, split="sealed_final")
    except Exception as error:
        raise SealedCaptureViolation(f"sealed_final validation failed: {error}") from error
    if payload.get("complete") is not True:
        raise SealedCaptureViolation("sealed_final capture is not complete")
    if payload.get("expected_cases") != 120 or len(runs) != 360:
        raise SealedCaptureViolation("sealed_final publication requires 120 cases and 360 runs")
    config = load_successor_config(repository_root)
    frozen = verify_successor_runtime_config(repository_root)
    expected_controls = {
        "configured_model": config.paired.model,
        "config_sha256": frozen.config_sha256,
        "model": config.paired.model,
        "provider": config.paired.provider,
        "toolset_id": config.paired.toolset_id,
    }
    for field, expected in expected_controls.items():
        if payload.get(field) != expected:
            raise SealedCaptureViolation(f"sealed_final capture {field} drifted")
    data_manifest = json.loads((config.root / "data" / "manifest.json").read_text(encoding="utf-8"))
    if payload.get("runtime_dataset_sha256") != data_manifest["runtime_sha256"]["sealed_final"]:
        raise SealedCaptureViolation("sealed_final runtime dataset drifted")
    cases = load_runtime_cases(repository_root, split="sealed_final")
    expected_families = {case.case_id: case.family for case in cases}
    observed_ids = {str(run["case_id"]) for run in runs}
    if observed_ids != set(expected_families):
        raise SealedCaptureViolation("sealed_final case identities drifted")
    if any(run.get("family") != expected_families[str(run["case_id"])] for run in runs):
        raise SealedCaptureViolation("sealed_final case families drifted")
    return _json_content(payload)


def _manifest_content(capture_content: str) -> str:
    return _json_content(
        {
            "capture_sha256": _sha256_content(capture_content),
            "expected_cases": 120,
            "expected_runs": 360,
            "published_before_scoring": True,
            "schema_version": "1",
            "scorer_oracles_loaded": False,
            "split": "sealed_final",
            "status": "immutable_capture",
        }
    )


def publish_sealed_capture(
    repository_root: Path,
    *,
    capture_path: Path,
    results_root: Path | None = None,
) -> dict[str, int | str]:
    """Publish complete provider outputs before scorer-only inputs are opened."""

    content = _validated_sealed_content(repository_root, capture_path)
    config = load_successor_config(repository_root)
    if results_root is None:
        results_root = config.root / "results"
    results_root.mkdir(parents=True, exist_ok=True)
    capture_output = results_root / "gemini-sealed-capture.json"
    manifest_output = results_root / "sealed-capture-manifest.json"
    manifest = _manifest_content(content)
    for path, expected in ((capture_output, content), (manifest_output, manifest)):
        if path.exists() and path.read_text(encoding="utf-8") != expected:
            raise SealedCaptureViolation(f"refusing to overwrite sealed evidence: {path.name}")
    capture_output.write_text(content, encoding="utf-8")
    manifest_output.write_text(manifest, encoding="utf-8")
    return {"cases": 120, "runs": 360, "status": "published"}


def verify_sealed_capture(
    repository_root: Path,
    *,
    results_root: Path | None = None,
) -> dict[str, int | str]:
    config = load_successor_config(repository_root)
    if results_root is None:
        results_root = config.root / "results"
    capture_path = results_root / "gemini-sealed-capture.json"
    manifest_path = results_root / "sealed-capture-manifest.json"
    content = _validated_sealed_content(repository_root, capture_path)
    expected_manifest = _manifest_content(content)
    if (
        not manifest_path.is_file()
        or manifest_path.read_text(encoding="utf-8") != expected_manifest
    ):
        raise SealedCaptureViolation("sealed capture manifest differs")
    return {"cases": 120, "runs": 360, "status": "verified"}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    if args.check:
        report = verify_sealed_capture(root)
    else:
        if args.capture is None:
            raise SystemExit("--capture is required when publishing")
        report = publish_sealed_capture(root, capture_path=args.capture)
    print(
        f"successor sealed capture: cases={report['cases']} "
        f"runs={report['runs']} status={report['status']}"
    )


if __name__ == "__main__":
    main()
