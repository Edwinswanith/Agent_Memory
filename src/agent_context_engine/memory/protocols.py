"""Backend-neutral contracts for agent-memory host integrations."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable

from agent_context_engine.memory.model import (
    ClaimExplanation,
    ClaimRecord,
    CompiledContext,
    MemoryRecord,
    MemorySearchResult,
)


@runtime_checkable
class MemoryEngine(Protocol):
    """The trusted, tenant-scoped memory surface consumed by tool adapters.

    Implementations own scope selection. Model-supplied tool arguments cannot choose a namespace.
    """

    @property
    def namespace(self) -> str: ...

    def remember(
        self,
        text: str,
        *,
        memory_id: str | None = None,
        operation_id: str | None = None,
        event_time: datetime | None = None,
    ) -> MemoryRecord: ...

    def search(self, query: str, *, top_k: int = 5) -> tuple[MemorySearchResult, ...]: ...

    def compile_context(
        self,
        query: str,
        *,
        top_k: int = 8,
        max_chars: int = 4_000,
    ) -> CompiledContext: ...

    def get_current(self, subject_id: str, predicate: str) -> ClaimRecord | None: ...

    def get_as_of(
        self,
        subject_id: str,
        predicate: str,
        valid_at: datetime,
    ) -> ClaimRecord | None: ...

    def get_as_known_at(
        self,
        subject_id: str,
        predicate: str,
        known_at: datetime,
        *,
        valid_at: datetime | None = None,
    ) -> ClaimRecord | None: ...

    def explain_claim(self, claim_id: str) -> ClaimExplanation: ...
