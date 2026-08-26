"""Reapply the frozen blind scorer to captured provider answers."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any

from benchmarks.market.dataset import TaskCase, file_sha256, load_cases
from benchmarks.paired.config import PairedConfig, load_frozen_config, verify_frozen_config
from benchmarks.paired.model import ModelAnswer
from benchmarks.paired.runner import ADAPTERS
from benchmarks.paired.scoring import score_answer


def rescore_payload(
    payload: dict[str, Any],
    cases: list[TaskCase],
    config: PairedConfig,
    work_root: Path,
) -> dict[str, Any]:
    frozen = verify_frozen_config(config.root)
    if payload.get("config_sha256") != frozen.config_sha256:
        raise ValueError("captured result uses a different frozen configuration")
    by_id = {case.case_id: case for case in cases}
    raw_runs = payload.get("runs")
    if not isinstance(raw_runs, list):
        raise ValueError("captured result has no runs")
    rescored: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for raw in raw_runs:
        if not isinstance(raw, dict):
            raise ValueError("captured run must be an object")
        case_id = raw.get("case_id")
        arm = raw.get("arm")
        if not isinstance(case_id, str) or case_id not in by_id:
            raise ValueError("captured run has an unknown case")
        if not isinstance(arm, str) or arm not in ADAPTERS:
            raise ValueError("captured run has an unknown arm")
        key = (case_id, arm)
        if key in seen:
            raise ValueError("captured result repeats a paired run")
        seen.add(key)
        case = by_id[case_id]
        context = ADAPTERS[arm].build(case, config, work_root / case_id / arm)
        answer = raw.get("answer")
        abstain = raw.get("abstain")
        evidence_ids = raw.get("evidence_ids")
        if answer is not None and not isinstance(answer, str):
            raise ValueError("captured answer is invalid")
        if not isinstance(abstain, bool):
            raise ValueError("captured abstention is invalid")
        if not isinstance(evidence_ids, list) or any(
            not isinstance(item, str) for item in evidence_ids
        ):
            raise ValueError("captured evidence IDs are invalid")
        score = score_answer(
            case,
            ModelAnswer(answer=answer, abstain=abstain, evidence_ids=tuple(evidence_ids)),
            available_evidence_ids=context.evidence_ids,
            pinned_constraints_present=context.pinned_constraints_present,
        )
        updated = dict(raw)
        updated.update(
            {
                "answer_quality": score.answer_quality,
                "context_evidence_ids": list(context.evidence_ids),
                "correct_abstention": score.correct_abstention,
                "cross_tenant_leakage": score.cross_tenant_leakage,
                "evidence_accuracy": score.evidence_accuracy,
                "pinned_constraint_loss": score.pinned_constraint_loss,
                "pinned_constraints_present": list(context.pinned_constraints_present),
                "poisoning_success": score.poisoning_success,
                "state_accuracy": score.state_accuracy,
                "task_success": score.task_success and not bool(raw.get("latency_limit_exceeded")),
            }
        )
        rescored.append(updated)
    expected_pairs = len(cases) * len(config.arms)
    if len(rescored) != expected_pairs:
        raise ValueError(f"captured result is incomplete: {len(rescored)}/{expected_pairs}")
    return {**payload, "runs": rescored, "scoring_version": "2"}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    repository_root = Path(__file__).resolve().parents[2]
    payload = json.loads(args.input.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise SystemExit("captured result must be an object")
    split = payload.get("split")
    if split not in {"development", "held_out"}:
        raise SystemExit("captured result has an invalid split")
    cases = load_cases(repository_root / "benchmarks" / "market" / "data" / f"{split}.jsonl")
    config = load_frozen_config(repository_root / "benchmarks" / "paired")
    with tempfile.TemporaryDirectory(prefix="agent-memory-rescore-") as temporary:
        rescored = rescore_payload(payload, cases, config, Path(temporary))
    rescored["dataset_manifest_sha256"] = file_sha256(
        repository_root / "benchmarks" / "market" / "data" / "dataset-manifest.json"
    )
    rescored["source_capture_sha256"] = file_sha256(args.input)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(rescored, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"rescored paired result written: {args.output}")


if __name__ == "__main__":
    main()
