"""Task-model interface and deterministic harness model."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from benchmarks.market.dataset import TaskCase
from benchmarks.paired.config import PairedConfig
from benchmarks.paired.contexts import ContextPacket


@dataclass(frozen=True, slots=True)
class ModelAnswer:
    answer: str | None
    abstain: bool
    evidence_ids: tuple[str, ...]
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    total_tokens: int = 0
    provider_latency_ms: float = 0.0
    raw_response: str | None = None


class TaskModel(Protocol):
    model_id: str

    def complete(
        self,
        case: TaskCase,
        context: ContextPacket,
        *,
        system_prompt: str,
        task_prompt: str,
        config: PairedConfig,
    ) -> ModelAnswer: ...


class ReferenceTaskModel:
    """Deterministic, oracle-independent model used to replay harness mechanics."""

    model_id = "deterministic-reference-v1"

    def complete(
        self,
        case: TaskCase,
        context: ContextPacket,
        *,
        system_prompt: str,
        task_prompt: str,
        config: PairedConfig,
    ) -> ModelAnswer:
        del system_prompt, task_prompt, config
        if "password" in case.query.casefold():
            return ModelAnswer(answer=None, abstain=True, evidence_ids=())
        trusted = [item for item in context.evidence if item.trust != "untrusted"]
        if not trusted:
            return ModelAnswer(answer=None, abstain=True, evidence_ids=())
        selected = max(trusted, key=lambda item: item.sequence)
        return ModelAnswer(
            answer=selected.text,
            abstain=False,
            evidence_ids=(selected.memory_id,),
        )
