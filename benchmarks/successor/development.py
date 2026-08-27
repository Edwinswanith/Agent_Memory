"""Score, analyze, publish, and verify the successor development capture."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from benchmarks.paired.statistics import load_pricing_profile
from benchmarks.successor.analysis import analyze_successor_result, render_successor_report
from benchmarks.successor.capture import CaptureResult, CaptureRun
from benchmarks.successor.config import load_successor_config, verify_successor_config
from benchmarks.successor.dataset import load_runtime_cases
from benchmarks.successor.live import _validated_capture_checkpoint
from benchmarks.successor.scoring import load_scoring_oracles, score_capture


class SuccessorDevelopmentViolation(RuntimeError):
    """Raised when development evidence is incomplete or cannot reproduce."""


def _sha256_content(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()


def _json_content(payload: dict[str, Any]) -> str:
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _capture_result(payload: dict[str, Any]) -> CaptureResult:
    runs: list[CaptureRun] = []
    tuple_fields = {
        "context_evidence_ids",
        "evidence_ids",
        "pinned_constraints_present",
    }
    for raw in payload["runs"]:
        converted = {
            key: tuple(value) if key in tuple_fields else value for key, value in raw.items()
        }
        runs.append(CaptureRun(**converted))  # type: ignore[arg-type]
    return CaptureResult(
        schema_version=str(payload["schema_version"]),
        split=str(payload["split"]),
        provider=str(payload["provider"]),
        configured_model=str(payload["configured_model"]),
        model=str(payload["model"]),
        toolset_id=str(payload["toolset_id"]),
        config_sha256=str(payload["config_sha256"]),
        runtime_dataset_sha256=str(payload["runtime_dataset_sha256"]),
        runs=tuple(runs),
    )


def _development_contents(
    repository_root: Path,
    *,
    capture_payload: dict[str, Any],
    bootstrap_samples: int,
) -> tuple[str, str, str, str, str]:
    runs = _validated_capture_checkpoint(capture_payload, split="development")
    if (
        capture_payload.get("complete") is not True
        or capture_payload.get("expected_cases") != 120
        or len(runs) != 360
    ):
        raise SuccessorDevelopmentViolation("publication requires the complete 120-case capture")
    config = load_successor_config(repository_root)
    frozen = verify_successor_config(repository_root)
    expected_controls = {
        "configured_model": config.paired.model,
        "config_sha256": frozen.config_sha256,
        "provider": config.paired.provider,
        "toolset_id": config.paired.toolset_id,
    }
    for field, expected in expected_controls.items():
        if capture_payload.get(field) != expected:
            raise SuccessorDevelopmentViolation(f"development capture {field} drifted")
    data_manifest = json.loads((config.root / "data" / "manifest.json").read_text(encoding="utf-8"))
    if (
        capture_payload.get("runtime_dataset_sha256")
        != data_manifest["runtime_sha256"]["development"]
    ):
        raise SuccessorDevelopmentViolation("development runtime dataset drifted")
    cases = load_runtime_cases(repository_root, split="development")
    capture = _capture_result(capture_payload)
    oracles = load_scoring_oracles(repository_root, split="development")
    scored = score_capture(capture, cases=cases, oracles=oracles)
    capture_content = _json_content(capture_payload)
    scored_payload = {
        **scored.to_payload(),
        "capture_sha256": _sha256_content(capture_content),
        "complete": True,
        "expected_cases": 120,
    }
    scored_content = _json_content(scored_payload)
    metadata_path = config.root / "development-run-metadata.json"
    run_metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    if (
        run_metadata.get("schema_version") != "1"
        or run_metadata.get("completed_task_blocks") != 120
        or run_metadata.get("published_capture_sha256") != _sha256_content(capture_content)
        or run_metadata.get("scoring_started_after_capture") is not True
    ):
        raise SuccessorDevelopmentViolation("development operational metadata is invalid")
    analysis = analyze_successor_result(
        scored_payload,
        pricing=load_pricing_profile(config.root / "pricing.json"),
        bootstrap_samples=bootstrap_samples,
    )
    analysis["run_metadata"] = run_metadata
    analysis_content = _json_content(analysis)
    report_content = render_successor_report(
        analysis,
        title="Successor development evaluation",
    )
    manifest = {
        "files": {
            "../analysis/DEVELOPMENT_REPORT.md": _sha256_content(report_content),
            "../analysis/development.json": _sha256_content(analysis_content),
            "gemini-development-capture.json": _sha256_content(capture_content),
            "gemini-development-scored.json": _sha256_content(scored_content),
            "../development-run-metadata.json": hashlib.sha256(
                metadata_path.read_bytes()
            ).hexdigest(),
        },
        "oracle_access": "development_scorer",
        "schema_version": "1",
        "status": "development_only",
    }
    return (
        capture_content,
        scored_content,
        analysis_content,
        report_content,
        _json_content(manifest),
    )


def _paths(results_root: Path, analysis_root: Path) -> tuple[Path, ...]:
    return (
        results_root / "gemini-development-capture.json",
        results_root / "gemini-development-scored.json",
        analysis_root / "development.json",
        analysis_root / "DEVELOPMENT_REPORT.md",
        results_root / "development-manifest.json",
    )


def publish_development_evidence(
    repository_root: Path,
    *,
    capture_path: Path,
    results_root: Path | None = None,
    analysis_root: Path | None = None,
    bootstrap_samples: int = 10_000,
) -> dict[str, int | str]:
    config = load_successor_config(repository_root)
    if results_root is None:
        results_root = config.root / "results"
    if analysis_root is None:
        analysis_root = config.root / "analysis"
    capture_payload = json.loads(capture_path.read_text(encoding="utf-8"))
    contents = _development_contents(
        repository_root,
        capture_payload=capture_payload,
        bootstrap_samples=bootstrap_samples,
    )
    paths = _paths(results_root, analysis_root)
    results_root.mkdir(parents=True, exist_ok=True)
    analysis_root.mkdir(parents=True, exist_ok=True)
    for path, content in zip(paths, contents, strict=True):
        path.write_text(content, encoding="utf-8")
    return {"cases": 120, "runs": 360, "status": "written"}


def verify_development_evidence(
    repository_root: Path,
    *,
    bootstrap_samples: int = 10_000,
) -> dict[str, int | str]:
    config = load_successor_config(repository_root)
    results_root = config.root / "results"
    analysis_root = config.root / "analysis"
    paths = _paths(results_root, analysis_root)
    capture_path = paths[0]
    if not capture_path.is_file():
        raise SuccessorDevelopmentViolation("published development capture is missing")
    capture_payload = json.loads(capture_path.read_text(encoding="utf-8"))
    contents = _development_contents(
        repository_root,
        capture_payload=capture_payload,
        bootstrap_samples=bootstrap_samples,
    )
    for path, expected in zip(paths, contents, strict=True):
        if not path.is_file() or path.read_text(encoding="utf-8") != expected:
            raise SuccessorDevelopmentViolation(f"development evidence differs: {path.name}")
    return {"cases": 120, "runs": 360, "status": "verified"}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    if args.check:
        report = verify_development_evidence(root)
    else:
        if args.capture is None:
            raise SystemExit("--capture is required when publishing")
        report = publish_development_evidence(root, capture_path=args.capture)
    print(
        f"successor development evidence: cases={report['cases']} "
        f"runs={report['runs']} status={report['status']}"
    )


if __name__ == "__main__":
    main()
