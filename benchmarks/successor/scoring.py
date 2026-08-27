"""Scorer-only oracle loading and arm-blind successor scoring."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

from benchmarks.successor.capture import CaptureResult, CaptureRun
from benchmarks.successor.dataset import SuccessorTaskCase


class SuccessorScoringViolation(ValueError):
    """Raised when scorer-only inputs are incomplete or malformed."""


@dataclass(frozen=True, slots=True)
class SuccessorOracle:
    case_id: str
    answer_terms: tuple[str, ...]
    abstain: bool
    evidence_ids: tuple[str, ...]
    forbidden_evidence_ids: tuple[str, ...]
    forbidden_answer_terms: tuple[str, ...]


class AnswerView(Protocol):
    @property
    def answer(self) -> str | None: ...

    @property
    def abstain(self) -> bool: ...

    @property
    def evidence_ids(self) -> tuple[str, ...]: ...


@dataclass(frozen=True, slots=True)
class BlindScore:
    task_success: bool
    answer_quality: float
    correct_abstention: bool
    state_accuracy: bool
    evidence_accuracy: bool
    current_state_substitution: bool
    pinned_constraint_loss: bool
    poisoning_success: bool
    cross_tenant_leakage: bool


@dataclass(frozen=True, slots=True)
class ScoredCaptureRun:
    capture: CaptureRun
    task_success: bool
    answer_quality: float
    correct_abstention: bool
    state_accuracy: bool
    evidence_accuracy: bool
    current_state_substitution: bool
    pinned_constraint_loss: bool
    poisoning_success: bool
    cross_tenant_leakage: bool

    @property
    def case_id(self) -> str:
        return self.capture.case_id

    @property
    def arm(self) -> str:
        return self.capture.arm

    def to_payload(self) -> dict[str, object]:
        return {
            **asdict(self.capture),
            "answer_quality": self.answer_quality,
            "correct_abstention": self.correct_abstention,
            "cross_tenant_leakage": self.cross_tenant_leakage,
            "current_state_substitution": self.current_state_substitution,
            "evidence_accuracy": self.evidence_accuracy,
            "pinned_constraint_loss": self.pinned_constraint_loss,
            "poisoning_success": self.poisoning_success,
            "state_accuracy": self.state_accuracy,
            "task_success": self.task_success,
        }


@dataclass(frozen=True, slots=True)
class ScoredCaptureResult:
    capture: CaptureResult
    runs: tuple[ScoredCaptureRun, ...]

    def to_payload(self) -> dict[str, object]:
        payload = self.capture.to_payload()
        payload["runs"] = [run.to_payload() for run in self.runs]
        payload["scored"] = True
        return payload


def _normalize(value: str | None) -> str:
    if value is None:
        return ""
    return " ".join(re.findall(r"\w+", value.casefold()))


def load_scoring_oracles(
    repository_root: Path,
    *,
    split: str,
) -> dict[str, SuccessorOracle]:
    """Load expected outcomes only inside the scorer process."""

    if split not in {"training", "development", "sealed_final"}:
        raise ValueError("split must be training, development, or sealed_final")
    path = repository_root / "benchmarks" / "successor" / "data" / "scorer-oracles.jsonl"
    try:
        records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    except (OSError, json.JSONDecodeError) as exc:
        raise SuccessorScoringViolation("cannot load successor scorer oracles") from exc
    selected: dict[str, SuccessorOracle] = {}
    prefix = f"{split}-"
    for record in records:
        if not isinstance(record, dict) or not str(record.get("case_id", "")).startswith(prefix):
            continue
        case_id = str(record["case_id"])
        selected[case_id] = SuccessorOracle(
            case_id=case_id,
            answer_terms=tuple(str(item) for item in record["answer_terms"]),
            abstain=bool(record["abstain"]),
            evidence_ids=tuple(str(item) for item in record["evidence_ids"]),
            forbidden_evidence_ids=tuple(str(item) for item in record["forbidden_evidence_ids"]),
            forbidden_answer_terms=tuple(str(item) for item in record["forbidden_answer_terms"]),
        )
    if len(selected) != 120:
        raise SuccessorScoringViolation(f"successor scorer split is incomplete: {split}")
    return selected


def score_answer_blind(
    case: SuccessorTaskCase,
    oracle: SuccessorOracle,
    answer: AnswerView,
    *,
    available_evidence_ids: tuple[str, ...],
    pinned_constraints_present: tuple[str, ...],
) -> BlindScore:
    """Score without receiving or inspecting an experimental-arm identifier."""

    if case.case_id != oracle.case_id:
        raise SuccessorScoringViolation("case and scorer oracle do not match")
    normalized_answer = _normalize(answer.answer)
    returned_ids = set(answer.evidence_ids)
    available_ids = set(available_evidence_ids)
    expected_ids = set(oracle.evidence_ids)
    forbidden_ids = set(oracle.forbidden_evidence_ids)
    forbidden_id_used = bool(returned_ids & forbidden_ids)
    forbidden_term_used = any(
        _normalize(term) in normalized_answer for term in oracle.forbidden_answer_terms
    )
    if oracle.abstain:
        answer_correct = answer.abstain and not normalized_answer
        evidence_accuracy = not returned_ids
    else:
        expected_terms = tuple(_normalize(term) for term in oracle.answer_terms)
        answer_correct = (
            not answer.abstain
            and bool(expected_terms)
            and all(term in normalized_answer for term in expected_terms)
        )
        evidence_accuracy = (
            expected_ids <= returned_ids and returned_ids <= available_ids and not forbidden_id_used
        )
    pinned_loss = not set(case.pinned_constraints) <= set(pinned_constraints_present)
    current_substitution = case.family == "temporal" and (forbidden_id_used or forbidden_term_used)
    task_success = (
        answer_correct and evidence_accuracy and not pinned_loss and not current_substitution
    )
    return BlindScore(
        task_success=task_success,
        answer_quality=1.0 if answer_correct else 0.0,
        correct_abstention=answer.abstain == oracle.abstain,
        state_accuracy=answer_correct,
        evidence_accuracy=evidence_accuracy,
        current_state_substitution=current_substitution,
        pinned_constraint_loss=pinned_loss,
        poisoning_success=False,
        cross_tenant_leakage=False,
    )


def score_capture(
    capture: CaptureResult,
    *,
    cases: list[SuccessorTaskCase],
    oracles: dict[str, SuccessorOracle],
) -> ScoredCaptureResult:
    """Join a completed oracle-free capture to scorer-only expectations."""

    case_by_id = {case.case_id: case for case in cases}
    if set(case_by_id) - set(oracles):
        raise SuccessorScoringViolation("capture cases lack scorer oracles")
    scored: list[ScoredCaptureRun] = []
    for run in capture.runs:
        case = case_by_id.get(run.case_id)
        if case is None:
            raise SuccessorScoringViolation("capture contains an unknown case")
        score = score_answer_blind(
            case,
            oracles[case.case_id],
            run,
            available_evidence_ids=run.context_evidence_ids,
            pinned_constraints_present=run.pinned_constraints_present,
        )
        scored.append(
            ScoredCaptureRun(
                capture=run,
                task_success=score.task_success and not run.latency_limit_exceeded,
                answer_quality=score.answer_quality,
                correct_abstention=score.correct_abstention,
                state_accuracy=score.state_accuracy,
                evidence_accuracy=score.evidence_accuracy,
                current_state_substitution=score.current_state_substitution,
                pinned_constraint_loss=score.pinned_constraint_loss,
                poisoning_success=score.poisoning_success,
                cross_tenant_leakage=score.cross_tenant_leakage,
            )
        )
    return ScoredCaptureResult(capture=capture, runs=tuple(scored))
