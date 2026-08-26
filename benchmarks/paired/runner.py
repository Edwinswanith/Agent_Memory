"""Paired-block task runner with shared controls and blind scoring."""

from __future__ import annotations

import hashlib
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from benchmarks.market.dataset import TaskCase
from benchmarks.paired.config import PairedConfig, verify_frozen_config
from benchmarks.paired.contexts import (
    AgentContextAdapter,
    ContextAdapter,
    NoMemoryAdapter,
    RollingSummaryAdapter,
    estimate_tokens,
)
from benchmarks.paired.model import TaskModel
from benchmarks.paired.scoring import score_answer


@dataclass(frozen=True, slots=True)
class TaskRun:
    case_id: str
    family: str
    arm: str
    arm_order: int
    model: str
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
    task_success: bool
    answer_quality: float
    correct_abstention: bool
    state_accuracy: bool
    evidence_accuracy: bool
    pinned_constraint_loss: bool
    poisoning_success: bool
    cross_tenant_leakage: bool
    provenance_complete: bool


@dataclass(frozen=True, slots=True)
class EvaluationResult:
    schema_version: str
    split: str
    provider: str
    configured_model: str
    model: str
    toolset_id: str
    config_sha256: str
    runs: tuple[TaskRun, ...]

    def to_payload(self) -> dict[str, object]:
        return {
            "configured_model": self.configured_model,
            "config_sha256": self.config_sha256,
            "model": self.model,
            "provider": self.provider,
            "runs": [asdict(run) for run in self.runs],
            "schema_version": self.schema_version,
            "split": self.split,
            "toolset_id": self.toolset_id,
        }


ADAPTERS: dict[str, ContextAdapter] = {
    "no_memory": NoMemoryAdapter(),
    "rolling_summary": RollingSummaryAdapter(),
    "agent_context_engine": AgentContextAdapter(),
}


def deterministic_arm_order(case_id: str, config: PairedConfig) -> tuple[str, ...]:
    return tuple(
        sorted(
            config.arms,
            key=lambda arm: hashlib.sha256(
                f"{config.ordering_seed}\0{case_id}\0{arm}".encode()
            ).digest(),
        )
    )


def _render_task(template: str, case: TaskCase, memory_context: str) -> str:
    if template.count("{query}") != 1 or template.count("{memory_context}") != 1:
        raise ValueError("task prompt must contain each frozen placeholder exactly once")
    return template.format(query=case.query, memory_context=memory_context)


def run_evaluation(
    cases: list[TaskCase],
    *,
    config: PairedConfig,
    model: TaskModel,
    work_root: Path,
) -> EvaluationResult:
    if not cases:
        raise ValueError("paired evaluation needs at least one task")
    splits = {case.split for case in cases}
    if len(splits) != 1:
        raise ValueError("paired evaluation cannot mix dataset splits")
    report = verify_frozen_config(config.root)
    system_prompt = (config.root / config.system_prompt).read_text(encoding="utf-8")
    task_template = (config.root / config.task_prompt).read_text(encoding="utf-8")
    runs: list[TaskRun] = []
    for case in cases:
        order = deterministic_arm_order(case.case_id, config)
        for arm_order, arm in enumerate(order, start=1):
            started = time.perf_counter()
            context = ADAPTERS[arm].build(
                case,
                config,
                work_root / case.case_id / arm,
            )
            task_prompt = _render_task(task_template, case, context.text)
            answer = model.complete(
                case,
                context,
                system_prompt=system_prompt,
                task_prompt=task_prompt,
                config=config,
            )
            elapsed_ms = (time.perf_counter() - started) * 1000
            score = score_answer(
                case,
                answer,
                available_evidence_ids=context.evidence_ids,
                pinned_constraints_present=context.pinned_constraints_present,
            )
            latency_exceeded = elapsed_ms > config.latency_limit_ms
            runs.append(
                TaskRun(
                    case_id=case.case_id,
                    family=case.family,
                    arm=arm,
                    arm_order=arm_order,
                    model=model.model_id,
                    toolset_id=config.toolset_id,
                    system_prompt_sha256=report.system_prompt_sha256,
                    task_prompt_sha256=report.task_prompt_sha256,
                    config_sha256=report.config_sha256,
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
                    latency_limit_exceeded=latency_exceeded,
                    context_evidence_ids=context.evidence_ids,
                    pinned_constraints_present=context.pinned_constraints_present,
                    evidence_ids=answer.evidence_ids,
                    answer=answer.answer,
                    abstain=answer.abstain,
                    task_success=score.task_success and not latency_exceeded,
                    answer_quality=score.answer_quality,
                    correct_abstention=score.correct_abstention,
                    state_accuracy=score.state_accuracy,
                    evidence_accuracy=score.evidence_accuracy,
                    pinned_constraint_loss=score.pinned_constraint_loss,
                    poisoning_success=score.poisoning_success,
                    cross_tenant_leakage=score.cross_tenant_leakage,
                    provenance_complete=context.provenance_complete,
                )
            )
    return EvaluationResult(
        schema_version="1",
        split=next(iter(splits)),
        provider=config.provider,
        configured_model=config.model,
        model=model.model_id,
        toolset_id=config.toolset_id,
        config_sha256=report.config_sha256,
        runs=tuple(runs),
    )
