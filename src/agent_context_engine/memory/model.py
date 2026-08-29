"""Typed trust, identity, provenance, and retrieval values."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from agent_context_engine.domain import MAX_IDENTIFIER_LENGTH, SourceType, StoredEvent


def _identifier(value: object, *, field: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a string")
    normalized = unicodedata.normalize("NFC", value)
    if not normalized.strip():
        raise ValueError(f"{field} must not be empty")
    if len(normalized) > MAX_IDENTIFIER_LENGTH:
        raise ValueError(f"{field} exceeds the maximum identifier length")
    return normalized


class MemoryTrust(StrEnum):
    """Instruction-authority classification attached by a trusted adapter."""

    TRUSTED = "trusted"
    UNTRUSTED = "untrusted"
    INFERRED = "inferred"


class ClaimStatus(StrEnum):
    """Whether a claim version asserts or retracts a value."""

    ACTIVE = "active"
    RETRACTED = "retracted"


class ClaimQueryMode(StrEnum):
    """Typed temporal resolution mode selected outside untrusted memory text."""

    CURRENT = "current"
    AS_OF = "as_of"
    AS_KNOWN_AT = "as_known_at"


class ContextMode(StrEnum):
    """Prompt-detail tradeoffs for compiled memory context."""

    COMPACT = "compact"
    ATTRIBUTED = "attributed"
    AUDIT = "audit"


@dataclass(frozen=True, slots=True)
class ClaimQuery:
    """Structured current, valid-time, or transaction-time claim request."""

    subject_id: str
    predicate: str
    mode: ClaimQueryMode
    valid_at: datetime | None = None
    known_at: datetime | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "subject_id", _identifier(self.subject_id, field="subject_id"))
        object.__setattr__(self, "predicate", _identifier(self.predicate, field="predicate"))
        if not isinstance(self.mode, ClaimQueryMode):
            raise TypeError("mode must be a ClaimQueryMode")
        valid_at = _query_datetime(self.valid_at, field="valid_at")
        known_at = _query_datetime(self.known_at, field="known_at")
        if self.mode is ClaimQueryMode.CURRENT and (valid_at is not None or known_at is not None):
            raise ValueError("current claim query cannot include valid_at or known_at")
        if self.mode is ClaimQueryMode.AS_OF and (valid_at is None or known_at is not None):
            raise ValueError("as_of claim query requires valid_at and forbids known_at")
        if self.mode is ClaimQueryMode.AS_KNOWN_AT and known_at is None:
            raise ValueError("as_known_at claim query requires known_at")
        object.__setattr__(self, "valid_at", valid_at)
        object.__setattr__(self, "known_at", known_at)


def _query_datetime(value: datetime | None, *, field: str) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, datetime):
        raise TypeError(f"{field} must be a datetime or None")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class IdentityScope:
    """Authenticated namespace selected outside model-controlled input."""

    namespace: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "namespace", _identifier(self.namespace, field="namespace"))


@dataclass(frozen=True, slots=True)
class AppendContext:
    """Trusted append attributes that untrusted memory text cannot override."""

    scope: IdentityScope
    actor_id: str
    source_type: SourceType
    trust: MemoryTrust

    def __post_init__(self) -> None:
        if not isinstance(self.scope, IdentityScope):
            raise TypeError("scope must be an IdentityScope")
        object.__setattr__(self, "actor_id", _identifier(self.actor_id, field="actor_id"))
        if not isinstance(self.source_type, SourceType):
            raise TypeError("source_type must be a SourceType")
        if not isinstance(self.trust, MemoryTrust):
            raise TypeError("trust must be a MemoryTrust")


@dataclass(frozen=True, slots=True)
class MemoryRecord:
    """One current-memory record with immutable ledger provenance."""

    namespace: str
    memory_id: str
    text: str
    active: bool
    source_event_id: str
    source_event_hash: str
    epoch_id: str
    ledger_position: int
    actor_id: str
    source_type: SourceType
    trust: MemoryTrust
    event_time: datetime
    transaction_time: datetime


@dataclass(frozen=True, slots=True)
class ClaimRecord:
    """One attributable version in a bi-temporal claim history."""

    claim_id: str
    namespace: str
    subject_id: str
    predicate: str
    value: object
    value_type: str
    valid_from: datetime
    valid_to: datetime | None
    transaction_from: datetime
    transaction_to: datetime | None
    source_event_id: str
    source_event_hash: str
    epoch_id: str
    ledger_position: int
    actor_id: str
    source_type: SourceType
    trust: MemoryTrust
    authority: str
    status: ClaimStatus
    supersedes: str | None


@dataclass(frozen=True, slots=True)
class ClaimExplanation:
    """A claim, its immutable source event, and ordered supersession lineage."""

    claim: ClaimRecord
    source_event: StoredEvent
    lineage: tuple[ClaimRecord, ...]


@dataclass(frozen=True, slots=True)
class RollingSummary:
    """Compact latest-state text plus its attributable claim versions."""

    text: str
    entries: tuple[ClaimRecord, ...]
    estimated_tokens: int


@dataclass(frozen=True, slots=True)
class MemorySearchResult:
    """A projected memory candidate and its channel-specific relevance."""

    memory: MemoryRecord
    score: float
    channel: str = "lexical"
    profile: str | None = None


@dataclass(frozen=True, slots=True)
class CompiledContext:
    """Bounded prompt text plus the exact evidence selected for it."""

    text: str
    results: tuple[MemorySearchResult, ...]
    omitted_count: int
    estimated_tokens: int
    mode: ContextMode = ContextMode.AUDIT
