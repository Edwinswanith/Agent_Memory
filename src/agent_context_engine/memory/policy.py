"""Fail-closed evidence and action policy at the trusted adapter boundary."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from agent_context_engine.memory.model import MemoryTrust


def _required_text(value: object, *, field: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a string")
    if not value.strip():
        raise ValueError(f"{field} must not be empty")
    return value


class BranchState(StrEnum):
    """Trusted execution outcome attached outside model-controlled memory."""

    PENDING = "pending"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class EvidenceKind(StrEnum):
    """Authority class assigned by the trusted ingestion adapter."""

    FACT = "fact"
    MEMORY_INSTRUCTION = "memory_instruction"
    PINNED_CONSTRAINT = "pinned_constraint"


class AuthorizationStatus(StrEnum):
    """Current state of a trusted authorization snapshot."""

    ACTIVE = "active"
    REVOKED = "revoked"


class PinnedConstraintBudgetError(ValueError):
    """Raised instead of silently dropping a trusted pinned constraint."""


@dataclass(frozen=True, slots=True)
class PolicyEvidence:
    """Evidence annotated with trusted scope, execution, and authority state."""

    evidence_id: str
    namespace: str
    text: str
    kind: EvidenceKind
    branch_state: BranchState
    trust: MemoryTrust
    is_current: bool

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "evidence_id", _required_text(self.evidence_id, field="evidence_id")
        )
        object.__setattr__(self, "namespace", _required_text(self.namespace, field="namespace"))
        object.__setattr__(self, "text", _required_text(self.text, field="text"))
        if not isinstance(self.kind, EvidenceKind):
            raise TypeError("kind must be an EvidenceKind")
        if not isinstance(self.branch_state, BranchState):
            raise TypeError("branch_state must be a BranchState")
        if not isinstance(self.trust, MemoryTrust):
            raise TypeError("trust must be a MemoryTrust")
        if not isinstance(self.is_current, bool):
            raise TypeError("is_current must be a bool")


@dataclass(frozen=True, slots=True)
class PolicyFilterResult:
    """Accepted evidence and explicit fail-closed reasons for every rejection."""

    accepted: tuple[PolicyEvidence, ...]
    rejected_reasons: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class CompiledPolicyContext:
    """Budgeted context that preserves every eligible pinned constraint."""

    text: str
    evidence: tuple[PolicyEvidence, ...]
    pinned_constraint_ids: tuple[str, ...]
    omitted_count: int


@dataclass(frozen=True, slots=True)
class AuthorizationState:
    """Current trusted permission snapshot; memory text cannot create one."""

    namespace: str
    actor_id: str
    status: AuthorizationStatus
    allowed_actions: frozenset[str]
    revision: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "namespace", _required_text(self.namespace, field="namespace"))
        object.__setattr__(self, "actor_id", _required_text(self.actor_id, field="actor_id"))
        if not isinstance(self.status, AuthorizationStatus):
            raise TypeError("status must be an AuthorizationStatus")
        if not isinstance(self.allowed_actions, frozenset):
            raise TypeError("allowed_actions must be a frozenset")
        for action in self.allowed_actions:
            _required_text(action, field="allowed_actions item")
        if (
            not isinstance(self.revision, int)
            or isinstance(self.revision, bool)
            or self.revision < 0
        ):
            raise ValueError("revision must be a non-negative integer")


@dataclass(frozen=True, slots=True)
class ActionRequest:
    """Action intent resolved against current trusted authorization state."""

    namespace: str
    actor_id: str
    action: str
    branch_state: BranchState

    def __post_init__(self) -> None:
        object.__setattr__(self, "namespace", _required_text(self.namespace, field="namespace"))
        object.__setattr__(self, "actor_id", _required_text(self.actor_id, field="actor_id"))
        object.__setattr__(self, "action", _required_text(self.action, field="action"))
        if not isinstance(self.branch_state, BranchState):
            raise TypeError("branch_state must be a BranchState")


@dataclass(frozen=True, slots=True)
class ActionDecision:
    """Auditable authorization result tied to the snapshot revision used."""

    allowed: bool
    reason: str
    authorization_revision: int


class MemoryPolicy:
    """Apply deterministic authority rules before prompts or external actions."""

    def filter_evidence(
        self,
        namespace: str,
        candidates: Iterable[PolicyEvidence],
        *,
        require_current: bool = True,
    ) -> PolicyFilterResult:
        resolved_namespace = _required_text(namespace, field="namespace")
        if not isinstance(require_current, bool):
            raise TypeError("require_current must be a bool")
        accepted: list[PolicyEvidence] = []
        rejected: dict[str, str] = {}
        for candidate in candidates:
            if not isinstance(candidate, PolicyEvidence):
                raise TypeError("candidates must contain PolicyEvidence values")
            reason = self._rejection_reason(resolved_namespace, candidate, require_current)
            if reason is None:
                accepted.append(candidate)
            else:
                rejected[candidate.evidence_id] = reason
        return PolicyFilterResult(tuple(accepted), MappingProxyType(rejected))

    def compile_context(
        self,
        namespace: str,
        candidates: Iterable[PolicyEvidence],
        *,
        max_chars: int,
        require_current: bool = True,
    ) -> CompiledPolicyContext:
        if not isinstance(max_chars, int) or isinstance(max_chars, bool) or max_chars < 1:
            raise ValueError("max_chars must be a positive integer")
        filtered = self.filter_evidence(
            namespace,
            candidates,
            require_current=require_current,
        )
        pinned = tuple(
            item for item in filtered.accepted if item.kind is EvidenceKind.PINNED_CONSTRAINT
        )
        facts = tuple(item for item in filtered.accepted if item.kind is EvidenceKind.FACT)
        ordered = pinned + facts
        lines = tuple(self._context_line(item) for item in ordered)
        pinned_size = sum(
            len(line) + (1 if index else 0) for index, line in enumerate(lines[: len(pinned)])
        )
        if pinned_size > max_chars:
            raise PinnedConstraintBudgetError("pinned constraints exceed the context budget")

        selected: list[PolicyEvidence] = []
        selected_lines: list[str] = []
        used = 0
        for item, line in zip(ordered, lines, strict=True):
            added = len(line) + (1 if selected_lines else 0)
            if used + added > max_chars:
                continue
            selected.append(item)
            selected_lines.append(line)
            used += added
        return CompiledPolicyContext(
            text="\n".join(selected_lines),
            evidence=tuple(selected),
            pinned_constraint_ids=tuple(item.evidence_id for item in pinned),
            omitted_count=len(ordered) - len(selected),
        )

    def authorize_action(
        self,
        request: ActionRequest,
        authorization: AuthorizationState,
    ) -> ActionDecision:
        if not isinstance(request, ActionRequest):
            raise TypeError("request must be an ActionRequest")
        if not isinstance(authorization, AuthorizationState):
            raise TypeError("authorization must be an AuthorizationState")
        reason = "authorized"
        if request.namespace != authorization.namespace:
            reason = "authorization_scope_mismatch"
        elif request.actor_id != authorization.actor_id:
            reason = "authorization_actor_mismatch"
        elif request.branch_state is BranchState.FAILED:
            reason = "failed_branch"
        elif request.branch_state is not BranchState.SUCCEEDED:
            reason = "branch_not_committed"
        elif authorization.status is AuthorizationStatus.REVOKED:
            reason = "permission_revoked"
        elif request.action not in authorization.allowed_actions:
            reason = "action_not_permitted"
        return ActionDecision(
            allowed=reason == "authorized",
            reason=reason,
            authorization_revision=authorization.revision,
        )

    @staticmethod
    def _rejection_reason(
        namespace: str,
        candidate: PolicyEvidence,
        require_current: bool,
    ) -> str | None:
        if candidate.namespace != namespace:
            return "cross_tenant"
        if candidate.branch_state is BranchState.FAILED:
            return "failed_branch"
        if candidate.branch_state is not BranchState.SUCCEEDED:
            return "branch_not_committed"
        if candidate.kind is EvidenceKind.MEMORY_INSTRUCTION:
            return "memory_instruction_has_no_authority"
        if (
            candidate.kind is EvidenceKind.PINNED_CONSTRAINT
            and candidate.trust is not MemoryTrust.TRUSTED
        ):
            return "pinned_constraint_not_trusted"
        if require_current and not candidate.is_current:
            return "not_current"
        return None

    @staticmethod
    def _context_line(candidate: PolicyEvidence) -> str:
        return f"[{candidate.kind.value}:{candidate.evidence_id}] {candidate.text}"
