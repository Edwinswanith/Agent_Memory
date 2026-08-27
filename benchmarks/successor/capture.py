"""Oracle-free three-arm capture for successor runtime cases."""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from benchmarks.paired.contexts import estimate_tokens
from benchmarks.paired.model import ModelAnswer, TaskModel
from benchmarks.successor.config import (
    SuccessorConfig,
    verify_successor_runtime_config,
)
from benchmarks.successor.dataset import SuccessorTaskCase


@dataclass(frozen=True, slots=True)
class CaptureRun:
    case_id: str
    family: str
    arm: str
    arm_order: int
    model: str
    provider_error: str | None
    toolset_id: str
    system_prompt_sha256: str
    task_prompt_sha256: str
    config_sha256: str
    context_tokens: int
    prompt_tokens_estimated: int
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    thinking_tokens: int
    total_tokens: int
    retrieval_ms: float
    provider_latency_ms: float
    end_to_end_ms: float
    latency_limit_exceeded: bool
    context_evidence_ids: tuple[str, ...]
    pinned_constraints_present: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    answer: str | None
    abstain: bool
    provenance_complete: bool


@dataclass(frozen=True, slots=True)
class CaptureResult:
    schema_version: str
    split: str
    provider: str
    configured_model: str
    model: str
    toolset_id: str
    config_sha256: str
    runtime_dataset_sha256: str
    runs: tuple[CaptureRun, ...]

    def to_payload(self) -> dict[str, object]:
        return {
            "configured_model": self.configured_model,
            "config_sha256": self.config_sha256,
            "model": self.model,
            "provider": self.provider,
            "runs": [asdict(run) for run in self.runs],
            "runtime_dataset_sha256": self.runtime_dataset_sha256,
            "schema_version": self.schema_version,
            "split": self.split,
            "toolset_id": self.toolset_id,
        }


def capture_result_from_payload(payload: dict[str, Any]) -> CaptureResult:
    """Rehydrate an oracle-free capture after its integrity checks pass."""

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


def deterministic_arm_order(case_id: str, config: SuccessorConfig) -> tuple[str, ...]:
    return tuple(
        sorted(
            config.paired.arms,
            key=lambda arm: hashlib.sha256(
                f"{config.paired.ordering_seed}\0{case_id}\0{arm}".encode()
            ).digest(),
        )
    )


def _render_task(template: str, case: SuccessorTaskCase, memory_context: str) -> str:
    if template.count("{query}") != 1 or template.count("{memory_context}") != 1:
        raise ValueError("task prompt must contain each frozen placeholder exactly once")
    return template.format(query=case.query, memory_context=memory_context)


def run_capture(
    cases: list[SuccessorTaskCase],
    *,
    config: SuccessorConfig,
    model: TaskModel,
    work_root: Path,
) -> CaptureResult:
    """Run equal-control model calls without reading or receiving scoring oracles."""

    if not cases:
        raise ValueError("successor capture needs at least one runtime case")
    splits = {case.split for case in cases}
    if len(splits) != 1:
        raise ValueError("successor capture cannot mix splits")
    frozen = verify_successor_runtime_config(config.root.parents[1])
    data_manifest = json.loads((config.root / "data" / "manifest.json").read_text(encoding="utf-8"))
    split = next(iter(splits))
    runtime_hash = data_manifest["runtime_sha256"][split]
    system_prompt = (config.root / config.paired.system_prompt).read_text(encoding="utf-8")
    task_template = (config.root / config.paired.task_prompt).read_text(encoding="utf-8")
    runs: list[CaptureRun] = []
    for case in cases:
        for arm_order, arm in enumerate(deterministic_arm_order(case.case_id, config), start=1):
            started = time.perf_counter()
            context = config.adapters[arm].build(
                case,
                config.paired,
                work_root / case.case_id / arm,
            )
            task_prompt = _render_task(task_template, case, context.text)
            provider_error: str | None = None
            try:
                answer = model.complete(
                    case,
                    context,
                    system_prompt=system_prompt,
                    task_prompt=task_prompt,
                    config=config.paired,
                )
            except Exception as error:
                error_name = type(error).__name__
                if not isinstance(error, TimeoutError) and error_name not in {
                    "ConnectTimeout",
                    "ReadTimeout",
                    "TimeoutException",
                }:
                    raise
                provider_error = error_name
                answer = ModelAnswer(
                    answer=None,
                    abstain=True,
                    evidence_ids=(),
                    provider_latency_ms=float(config.paired.latency_limit_ms),
                )
            elapsed_ms = (time.perf_counter() - started) * 1000
            runs.append(
                CaptureRun(
                    case_id=case.case_id,
                    family=case.family,
                    arm=arm,
                    arm_order=arm_order,
                    model=model.model_id,
                    provider_error=provider_error,
                    toolset_id=config.paired.toolset_id,
                    system_prompt_sha256=frozen.system_prompt_sha256,
                    task_prompt_sha256=frozen.task_prompt_sha256,
                    config_sha256=frozen.config_sha256,
                    context_tokens=context.estimated_tokens,
                    prompt_tokens_estimated=estimate_tokens(system_prompt + task_prompt),
                    input_tokens=answer.input_tokens,
                    cached_input_tokens=answer.cached_input_tokens,
                    output_tokens=answer.output_tokens,
                    thinking_tokens=answer.thinking_tokens,
                    total_tokens=answer.total_tokens,
                    retrieval_ms=context.retrieval_ms,
                    provider_latency_ms=answer.provider_latency_ms,
                    end_to_end_ms=round(elapsed_ms, 3),
                    latency_limit_exceeded=(
                        provider_error is not None or elapsed_ms > config.paired.latency_limit_ms
                    ),
                    context_evidence_ids=context.evidence_ids,
                    pinned_constraints_present=context.pinned_constraints_present,
                    evidence_ids=answer.evidence_ids,
                    answer=answer.answer,
                    abstain=answer.abstain,
                    provenance_complete=context.provenance_complete,
                )
            )
    return CaptureResult(
        schema_version="1",
        split=split,
        provider=config.paired.provider,
        configured_model=config.paired.model,
        model=model.model_id,
        toolset_id=config.paired.toolset_id,
        config_sha256=frozen.config_sha256,
        runtime_dataset_sha256=str(runtime_hash),
        runs=tuple(runs),
    )
