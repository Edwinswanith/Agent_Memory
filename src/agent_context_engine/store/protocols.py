"""Storage contracts consumed by ledger-backed memory engines."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Protocol, runtime_checkable

from agent_context_engine.domain import EventEnvelope, StoredEvent


@runtime_checkable
class EventLedger(Protocol):
    """Append-only, namespace-isolated, hash-chain-verified event storage."""

    @property
    def epoch_id(self) -> str: ...

    def append(self, event: EventEnvelope, *, idempotency_key: str) -> StoredEvent: ...

    def get(self, *, namespace: str, event_id: str) -> StoredEvent: ...

    def replay(self, *, namespace: str) -> Iterator[StoredEvent]: ...

    def replay_from(
        self,
        *,
        namespace: str,
        after_position: int,
        previous_hash: str,
    ) -> tuple[StoredEvent, ...]: ...

    def verify(self, *, namespace: str) -> bool: ...

    def close(self) -> None: ...
