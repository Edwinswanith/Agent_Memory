"""Reproduce the deterministic development run for paired-harness integrity."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any

from benchmarks.market.dataset import load_cases
from benchmarks.paired.config import load_frozen_config
from benchmarks.paired.model import ReferenceTaskModel
from benchmarks.paired.runner import run_evaluation


def _normalize(payload: dict[str, object]) -> dict[str, object]:
    runs = payload.get("runs")
    if not isinstance(runs, list):
        raise ValueError("paired result has no runs")
    normalized_runs: list[dict[str, Any]] = []
    for raw in runs:
        if not isinstance(raw, dict):
            raise ValueError("paired run must be an object")
        normalized = dict(raw)
        for field in ("end_to_end_ms", "provider_latency_ms", "retrieval_ms"):
            normalized[field] = 0.0
        normalized_runs.append(normalized)
    return {**payload, "runs": normalized_runs}


def reproduce(repository_root: Path) -> str:
    paired_root = repository_root / "benchmarks" / "paired"
    cases = load_cases(repository_root / "benchmarks" / "market" / "data" / "development.jsonl")
    config = load_frozen_config(paired_root)
    with tempfile.TemporaryDirectory(prefix="agent-memory-paired-") as temporary:
        result = run_evaluation(
            cases,
            config=config,
            model=ReferenceTaskModel(),
            work_root=Path(temporary),
        )
    return (
        json.dumps(
            _normalize(result.to_payload()),
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    repository_root = Path(__file__).resolve().parents[2]
    result_path = repository_root / "benchmarks" / "paired" / "results" / "reference.json"
    content = reproduce(repository_root)
    if args.check:
        if not result_path.is_file() or result_path.read_text(encoding="utf-8") != content:
            raise SystemExit("frozen paired reference result differs")
        print("paired reference result reproduced: development=40 runs=120")
        return
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result_path.write_text(content, encoding="utf-8")
    print(f"paired reference result written: {result_path}")


if __name__ == "__main__":
    main()
