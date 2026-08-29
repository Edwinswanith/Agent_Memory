"""Reproduce the deterministic successor harness reference artifacts."""

from __future__ import annotations

import argparse
import json
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

from benchmarks.paired.model import ReferenceTaskModel
from benchmarks.successor.capture import run_capture
from benchmarks.successor.config import load_successor_config, verify_successor_config
from benchmarks.successor.dataset import (
    GENERAL_FAMILIES,
    SuccessorTaskCase,
    load_runtime_cases,
    verify_successor_data,
)
from benchmarks.successor.scoring import load_scoring_oracles, score_capture


class SuccessorReproductionViolation(RuntimeError):
    """Raised when the frozen successor reference no longer reproduces."""


def _reference_cases(
    cases: list[SuccessorTaskCase], *, cases_per_family: int
) -> list[SuccessorTaskCase]:
    grouped: dict[str, list[SuccessorTaskCase]] = defaultdict(list)
    for case in sorted(cases, key=lambda item: item.case_id):
        grouped[case.family].append(case)
    selected = [case for family in GENERAL_FAMILIES for case in grouped[family][:cases_per_family]]
    expected = len(GENERAL_FAMILIES) * cases_per_family
    if len(selected) != expected:
        raise SuccessorReproductionViolation("successor reference selection is incomplete")
    return selected


def _normalize(payload: dict[str, object]) -> dict[str, object]:
    runs = payload.get("runs")
    if not isinstance(runs, list):
        raise SuccessorReproductionViolation("successor artifact has no runs")
    normalized_runs: list[dict[str, Any]] = []
    for raw in runs:
        if not isinstance(raw, dict):
            raise SuccessorReproductionViolation("successor run must be an object")
        normalized = dict(raw)
        for field in ("end_to_end_ms", "provider_latency_ms", "retrieval_ms"):
            normalized[field] = 0.0
        normalized_runs.append(normalized)
    return {**payload, "runs": normalized_runs}


def _json_content(payload: dict[str, object]) -> str:
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def reproduce_successor(
    repository_root: Path,
) -> tuple[str, str, int, int]:
    """Capture first, then score through the separate scorer-only interface."""

    verify_successor_data(repository_root)
    verify_successor_config(repository_root)
    config = load_successor_config(repository_root)
    all_cases = load_runtime_cases(repository_root, split="development")
    cases = _reference_cases(
        all_cases,
        cases_per_family=config.reference_cases_per_family,
    )
    with tempfile.TemporaryDirectory(prefix="agent-memory-successor-") as temporary:
        capture = run_capture(
            cases,
            config=config,
            model=ReferenceTaskModel(),
            work_root=Path(temporary),
        )
    capture_payload = _normalize(capture.to_payload())
    # This is the first point at which expected outcomes enter the process.
    oracles = load_scoring_oracles(repository_root, split="development")
    scored = score_capture(capture, cases=cases, oracles=oracles)
    scored_payload = _normalize(scored.to_payload())
    return (
        _json_content(capture_payload),
        _json_content(scored_payload),
        len(cases),
        len(capture.runs),
    )


def _result_paths(repository_root: Path) -> tuple[Path, Path]:
    root = repository_root / "benchmarks" / "successor" / "results"
    return root / "reference-capture.json", root / "reference-scored.json"


def write_successor_reproduction(repository_root: Path) -> dict[str, int | str]:
    capture, scored, case_count, run_count = reproduce_successor(repository_root)
    capture_path, scored_path = _result_paths(repository_root)
    capture_path.parent.mkdir(parents=True, exist_ok=True)
    capture_path.write_text(capture, encoding="utf-8")
    scored_path.write_text(scored, encoding="utf-8")
    return {
        "reference_cases": case_count,
        "reference_runs": run_count,
        "status": "written",
    }


def verify_successor_reproduction(repository_root: Path) -> dict[str, int | str]:
    capture, scored, case_count, run_count = reproduce_successor(repository_root)
    capture_path, scored_path = _result_paths(repository_root)
    if not capture_path.is_file() or capture_path.read_text(encoding="utf-8") != capture:
        raise SuccessorReproductionViolation("frozen successor capture differs")
    if not scored_path.is_file() or scored_path.read_text(encoding="utf-8") != scored:
        raise SuccessorReproductionViolation("frozen successor scored result differs")
    return {
        "reference_cases": case_count,
        "reference_runs": run_count,
        "status": "verified",
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    repository_root = Path(__file__).resolve().parents[2]
    report = (
        verify_successor_reproduction(repository_root)
        if args.check
        else write_successor_reproduction(repository_root)
    )
    print(
        "successor reference reproduced: "
        f"cases={report['reference_cases']} runs={report['reference_runs']} "
        f"status={report['status']}"
    )


if __name__ == "__main__":
    main()
