"""Resumable oracle-free Gemini capture for successor evaluation splits."""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

from benchmarks.market.live import read_gemini_api_key
from benchmarks.paired.gemini import GeminiTaskModel
from benchmarks.paired.model import TaskModel
from benchmarks.successor.capture import run_capture
from benchmarks.successor.config import (
    load_successor_config,
    verify_successor_runtime_config,
)
from benchmarks.successor.dataset import load_runtime_cases


class SuccessorLiveViolation(RuntimeError):
    """Raised when a live checkpoint cannot safely resume or publish."""


SCORE_FIELDS = {
    "answer_quality",
    "correct_abstention",
    "cross_tenant_leakage",
    "current_state_substitution",
    "evidence_accuracy",
    "pinned_constraint_loss",
    "poisoning_success",
    "state_accuracy",
    "task_success",
}


def _validated_capture_checkpoint(
    payload: object,
    *,
    split: str,
) -> list[dict[str, Any]]:
    """Validate an oracle-free checkpoint and return complete paired blocks."""

    if not isinstance(payload, dict) or payload.get("split") != split:
        raise SuccessorLiveViolation("capture checkpoint split is invalid")
    if not isinstance(payload.get("complete"), bool):
        raise SuccessorLiveViolation("capture checkpoint completion flag is invalid")
    expected_cases = payload.get("expected_cases")
    raw_runs = payload.get("runs")
    if (
        not isinstance(expected_cases, int)
        or isinstance(expected_cases, bool)
        or expected_cases < 1
        or not isinstance(raw_runs, list)
        or any(not isinstance(run, dict) for run in raw_runs)
    ):
        raise SuccessorLiveViolation("capture checkpoint shape is invalid")
    identities: set[tuple[str, str]] = set()
    blocks: dict[str, set[str]] = defaultdict(set)
    required_usage = (
        "cached_input_tokens",
        "input_tokens",
        "output_tokens",
        "thinking_tokens",
        "total_tokens",
    )
    for run in raw_runs:
        if SCORE_FIELDS & set(run):
            raise SuccessorLiveViolation("capture checkpoint contains scoring outcomes")
        if "provider_error" not in run:
            raise SuccessorLiveViolation("capture checkpoint lacks provider error accounting")
        provider_error = run["provider_error"]
        if provider_error is not None and not isinstance(provider_error, str):
            raise SuccessorLiveViolation("capture checkpoint provider error is invalid")
        case_id = run.get("case_id")
        arm = run.get("arm")
        if not isinstance(case_id, str) or arm not in {
            "no_memory",
            "rolling_summary",
            "agent_context_engine",
        }:
            raise SuccessorLiveViolation("capture checkpoint run identity is invalid")
        identity = (case_id, str(arm))
        if identity in identities:
            raise SuccessorLiveViolation("capture checkpoint repeats a run")
        identities.add(identity)
        blocks[case_id].add(str(arm))
        if any(not isinstance(run.get(field), int) for field in required_usage):
            raise SuccessorLiveViolation("capture checkpoint lacks token accounting")
        if run["total_tokens"] != (
            run["input_tokens"] + run["output_tokens"] + run["thinking_tokens"]
        ):
            raise SuccessorLiveViolation("capture checkpoint token totals do not reconcile")
        for control in ("model", "toolset_id", "config_sha256"):
            if run.get(control) != payload.get(control):
                raise SuccessorLiveViolation(f"capture checkpoint {control} drifted within runs")
    expected_arms = {"no_memory", "rolling_summary", "agent_context_engine"}
    if any(arms != expected_arms for arms in blocks.values()):
        raise SuccessorLiveViolation("capture checkpoint contains a partial task block")
    if len(blocks) > expected_cases or (payload["complete"] and len(blocks) != expected_cases):
        raise SuccessorLiveViolation("capture checkpoint case count is invalid")
    return raw_runs


def _write_checkpoint(
    output: Path,
    *,
    split: str,
    expected_cases: int,
    complete: bool,
    metadata: dict[str, object],
    runs: list[dict[str, Any]],
) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(
            {
                **metadata,
                "complete": complete,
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


def run_live_capture(
    repository_root: Path,
    *,
    split: str,
    limit: int | None = None,
    output: Path | None = None,
    state_root: Path | None = None,
    model: TaskModel | None = None,
) -> Path:
    """Capture provider outputs only; scorer oracles never enter this function."""

    if split not in {"development", "sealed_final"}:
        raise ValueError("split must be development or sealed_final")
    config = load_successor_config(repository_root)
    frozen = verify_successor_runtime_config(repository_root)
    cases = load_runtime_cases(repository_root, split=split)
    if limit is not None:
        if limit < 1:
            raise ValueError("limit must be positive")
        cases = cases[:limit]
    suffix = f"-{limit}" if limit is not None else ""
    if output is None:
        output = config.root / "scratch" / f"gemini-{split}{suffix}-capture.json"
    if state_root is None:
        state_root = config.root / "scratch" / "state" / split
    state_root.mkdir(parents=True, exist_ok=True)
    data_manifest = json.loads((config.root / "data" / "manifest.json").read_text(encoding="utf-8"))
    expected_model = config.paired.model if model is None else model.model_id
    expected_metadata: dict[str, object] = {
        "configured_model": config.paired.model,
        "config_sha256": frozen.config_sha256,
        "provider": config.paired.provider,
        "model": expected_model,
        "runtime_dataset_sha256": data_manifest["runtime_sha256"][split],
        "toolset_id": config.paired.toolset_id,
    }
    existing_runs: list[dict[str, Any]] = []
    task_block_attempts = 0
    if output.is_file():
        existing = json.loads(output.read_text(encoding="utf-8"))
        existing_runs = _validated_capture_checkpoint(existing, split=split)
        for key, value in expected_metadata.items():
            if existing.get(key) != value:
                raise SuccessorLiveViolation(f"capture checkpoint {key} drifted")
        if existing.get("expected_cases") != len(cases):
            raise SuccessorLiveViolation("capture checkpoint task selection drifted")
        raw_attempts = existing.get("task_block_attempts", len(existing_runs) // 3)
        if (
            not isinstance(raw_attempts, int)
            or isinstance(raw_attempts, bool)
            or raw_attempts < len(existing_runs) // 3
        ):
            raise SuccessorLiveViolation("capture checkpoint task attempt count is invalid")
        task_block_attempts = raw_attempts
    completed = {str(run["case_id"]) for run in existing_runs}
    if model is None:
        key = read_gemini_api_key(repository_root / ".env", os.environ)
        model = GeminiTaskModel(key, config.paired)
    for case in cases:
        if case.case_id in completed:
            continue
        task_block_attempts += 1
        _write_checkpoint(
            output,
            split=split,
            expected_cases=len(cases),
            complete=False,
            metadata={**expected_metadata, "task_block_attempts": task_block_attempts},
            runs=existing_runs,
        )
        with tempfile.TemporaryDirectory(
            prefix=f"{case.case_id}-",
            dir=state_root,
        ) as temporary:
            result = run_capture(
                [case],
                config=config,
                model=model,
                work_root=Path(temporary),
            )
        payload = result.to_payload()
        if expected_metadata["model"] != payload["model"]:
            raise SuccessorLiveViolation("capture checkpoint model drifted")
        existing_runs.extend(payload["runs"])  # type: ignore[arg-type]
        _write_checkpoint(
            output,
            split=split,
            expected_cases=len(cases),
            complete=False,
            metadata={**expected_metadata, "task_block_attempts": task_block_attempts},
            runs=existing_runs,
        )
        print(f"successor live progress: {len(existing_runs) // 3}/{len(cases)}")
    _write_checkpoint(
        output,
        split=split,
        expected_cases=len(cases),
        complete=len(existing_runs) == len(cases) * 3,
        metadata={**expected_metadata, "task_block_attempts": task_block_attempts},
        runs=existing_runs,
    )
    return output


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=("development", "sealed_final"), default="development")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    output = run_live_capture(root, split=args.split, limit=args.limit)
    print(f"successor live capture written: {output}")


if __name__ == "__main__":
    main()
