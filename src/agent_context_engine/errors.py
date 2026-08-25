"""Public exception hierarchy for the agent context engine."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from os import PathLike
from typing import ClassVar


class AgentContextError(Exception):
    """Base class for package-specific failures."""

    code: ClassVar[str] = "AGENT_CONTEXT_ERROR"


class EventValidationError(AgentContextError, ValueError):
    """Raised when an event cannot enter the canonical value domain."""

    code: ClassVar[str] = "EVENT_VALIDATION"


class LedgerError(AgentContextError):
    """Base class for ledger failures."""

    code: ClassVar[str] = "LEDGER_ERROR"


class EpochConflictError(LedgerError):
    """Raised when an operation requests a namespace's inactive epoch."""

    code: ClassVar[str] = "EPOCH_CONFLICT"

    def __init__(
        self,
        namespace: str,
        active_epoch_id: str,
        requested_epoch_id: str,
    ) -> None:
        self.namespace = namespace
        self.active_epoch_id = active_epoch_id
        self.requested_epoch_id = requested_epoch_id
        super().__init__("the requested ledger epoch is not active")


class IdempotencyConflictError(LedgerError):
    """Raised when an idempotency key is reused for different canonical bytes."""

    code: ClassVar[str] = "IDEMPOTENCY_CONFLICT"

    def __init__(self, namespace: str, idempotency_key: str) -> None:
        self.namespace = namespace
        self.idempotency_key = idempotency_key
        super().__init__("the idempotency key is already bound to another event")


class EventNotFoundError(LedgerError, LookupError):
    """Raised when an event is not visible in the exact requested scope."""

    code: ClassVar[str] = "EVENT_NOT_FOUND"

    def __init__(
        self,
        namespace: str | None = None,
        event_id: str | None = None,
    ) -> None:
        self.namespace = namespace
        self.event_id = event_id
        super().__init__("the requested event was not found")


class DuplicateEventError(LedgerError):
    """Raised when an event ID is reused within one chain scope."""

    code: ClassVar[str] = "DUPLICATE_EVENT"

    def __init__(self, namespace: str, epoch_id: str, event_id: str) -> None:
        self.namespace = namespace
        self.epoch_id = epoch_id
        self.event_id = event_id
        super().__init__("the event identifier already exists in the ledger scope")


class LedgerUnavailableError(LedgerError):
    """Raised when the backing ledger cannot complete an operation."""

    code: ClassVar[str] = "LEDGER_UNAVAILABLE"

    def __init__(
        self,
        operation: str,
        path: str | PathLike[str] | None = None,
    ) -> None:
        self.operation = operation
        self.path = None if path is None else str(path)
        super().__init__("the ledger is unavailable")


class IntegrityReason(StrEnum):
    """Stable machine-readable reasons for integrity failures."""

    CANONICAL_BYTES_MISMATCH = "CANONICAL_BYTES_MISMATCH"
    EVENT_ID_MISMATCH = "EVENT_ID_MISMATCH"
    HASH_MISMATCH = "HASH_MISMATCH"
    HEAD_MISMATCH = "HEAD_MISMATCH"
    POSITION_GAP = "POSITION_GAP"
    PREDECESSOR_MISMATCH = "PREDECESSOR_MISMATCH"
    SCOPE_MISMATCH = "SCOPE_MISMATCH"
    WRITE_MISMATCH = "WRITE_MISMATCH"


@dataclass(frozen=True, slots=True)
class IntegrityLocation:
    """Location of a failed ledger integrity assertion."""

    namespace: str
    epoch_id: str
    position: int | None = None
    event_id: str | None = None


class LedgerIntegrityError(LedgerError):
    """Raised when persisted ledger data violates its chain contract."""

    code: ClassVar[str] = "LEDGER_INTEGRITY"

    def __init__(
        self,
        reason: IntegrityReason,
        location: IntegrityLocation,
        detail: str,
    ) -> None:
        self.reason = reason
        self.location = location
        self.detail = detail
        super().__init__("ledger integrity verification failed")


class MemoryEngineError(AgentContextError):
    """Base class for projected memory failures."""

    code: ClassVar[str] = "MEMORY_ERROR"


class MemoryNotFoundError(MemoryEngineError, LookupError):
    """Raised when no active projected memory exists in the exact scope."""

    code: ClassVar[str] = "MEMORY_NOT_FOUND"

    def __init__(self) -> None:
        super().__init__("the requested memory was not found")


class ProjectionError(MemoryEngineError):
    """Raised when a derived projection cannot preserve ledger ordering."""

    code: ClassVar[str] = "PROJECTION_ERROR"

    def __init__(self) -> None:
        super().__init__("the memory projection is unavailable or inconsistent")
