"""Resumable live Gemini runner for paired development or held-out tasks."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from benchmarks.market.dataset import load_cases
from benchmarks.market.live import read_gemini_api_key
from benchmarks.paired.config import load_frozen_config, verify_frozen_config
from benchmarks.paired.gemini import GeminiTaskModel
from benchmarks.paired.runner import run_evaluation


def _write_checkpoint(
    output: Path,
    *,
    split: str,
    config_sha256: str,
    runs: list[dict[str, Any]],
    complete: bool,
    expected_cases: int,
) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(
            {
                "complete": complete,
                "config_sha256": config_sha256,
                "expected_cases": expected_cases,
                "runs": runs,
                "schema_version": "1",
                "split": split,
            },
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )


def run_live(repository_root: Path, *, split: str, limit: int | None = None) -> Path:
    if split not in {"development", "held_out"}:
        raise ValueError("split must be development or held_out")
    paired_root = repository_root / "benchmarks" / "paired"
    config = load_frozen_config(paired_root)
    frozen = verify_frozen_config(paired_root)
    key = read_gemini_api_key(repository_root / ".env", os.environ)
    cases = load_cases(repository_root / "benchmarks" / "market" / "data" / f"{split}.jsonl")
    if limit is not None:
        if limit < 1:
            raise ValueError("limit must be positive")
        cases = cases[:limit]
    suffix = f"-{limit}" if limit is not None else ""
    output = paired_root / "scratch" / f"gemini-{split}{suffix}.json"
    existing_runs: list[dict[str, Any]] = []
    if output.is_file():
        existing = json.loads(output.read_text(encoding="utf-8"))
        if not isinstance(existing, dict) or existing.get("config_sha256") != frozen.config_sha256:
            raise RuntimeError("existing live checkpoint uses a different frozen configuration")
        raw_runs = existing.get("runs")
        if not isinstance(raw_runs, list) or any(not isinstance(run, dict) for run in raw_runs):
            raise RuntimeError("existing live checkpoint is malformed")
        existing_runs = raw_runs
    completed = {str(run.get("case_id")) for run in existing_runs}
    model = GeminiTaskModel(key, config)
    for case in cases:
        if case.case_id in completed:
            continue
        result = run_evaluation(
            [case],
            config=config,
            model=model,
            work_root=paired_root / "scratch" / "state" / split,
        )
        existing_runs.extend(result.to_payload()["runs"])  # type: ignore[arg-type]
        _write_checkpoint(
            output,
            split=split,
            config_sha256=frozen.config_sha256,
            runs=existing_runs,
            complete=False,
            expected_cases=len(cases),
        )
        print(f"paired live progress: {len(existing_runs) // len(config.arms)}/{len(cases)}")
    _write_checkpoint(
        output,
        split=split,
        config_sha256=frozen.config_sha256,
        runs=existing_runs,
        complete=len(existing_runs) == len(cases) * len(config.arms),
        expected_cases=len(cases),
    )
    return output


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=("development", "held_out"), default="development")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    output = run_live(root, split=args.split, limit=args.limit)
    print(f"paired live result written: {output}")


if __name__ == "__main__":
    main()
