"""Public API for the Agent Context Engine reference implementation."""

from agent_context_engine.codec import (
    DOMAIN_SEPARATOR,
    GENESIS_HASH,
    canonical_serialize,
    compute_event_hash,
)
from agent_context_engine.domain import (
    MAX_CANONICAL_EVENT_BYTES,
    MAX_COLLECTION_MEMBERS,
    MAX_IDENTIFIER_LENGTH,
    MAX_JSON_DEPTH,
    EventEnvelope,
    SourceType,
    StoredEvent,
)
from agent_context_engine.errors import (
    AgentContextError,
    DuplicateEventError,
    EpochConflictError,
    EventNotFoundError,
    EventValidationError,
    IdempotencyConflictError,
    IntegrityLocation,
    IntegrityReason,
    LedgerError,
    LedgerIntegrityError,
    LedgerUnavailableError,
    MemoryEngineError,
    MemoryNotFoundError,
    ProjectionError,
)
from agent_context_engine.memory import (
    AppendContext,
    CompiledContext,
    IdentityScope,
    MemoryRecord,
    MemorySearchResult,
    MemoryTrust,
    SQLiteMemoryEngine,
)
from agent_context_engine.store import SQLiteEventLedger

__version__ = "0.4.0.dev0"

__all__ = (
    "DOMAIN_SEPARATOR",
    "GENESIS_HASH",
    "MAX_CANONICAL_EVENT_BYTES",
    "MAX_COLLECTION_MEMBERS",
    "MAX_IDENTIFIER_LENGTH",
    "MAX_JSON_DEPTH",
    "AgentContextError",
    "AppendContext",
    "CompiledContext",
    "DuplicateEventError",
    "EpochConflictError",
    "EventEnvelope",
    "EventNotFoundError",
    "EventValidationError",
    "IdempotencyConflictError",
    "IdentityScope",
    "IntegrityLocation",
    "IntegrityReason",
    "LedgerError",
    "LedgerIntegrityError",
    "LedgerUnavailableError",
    "MemoryEngineError",
    "MemoryNotFoundError",
    "MemoryRecord",
    "MemorySearchResult",
    "MemoryTrust",
    "ProjectionError",
    "SQLiteEventLedger",
    "SQLiteMemoryEngine",
    "SourceType",
    "StoredEvent",
    "__version__",
    "canonical_serialize",
    "compute_event_hash",
)
