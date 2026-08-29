"""PostgreSQL implementation of the canonical event ledger."""

from __future__ import annotations

import importlib
from collections.abc import Iterator
from contextlib import contextmanager
from threading import RLock
from typing import Any

from agent_context_engine.codec import GENESIS_HASH, canonical_serialize, compute_event_hash
from agent_context_engine.domain import EventEnvelope, StoredEvent
from agent_context_engine.errors import (
    DuplicateEventError,
    EpochConflictError,
    EventNotFoundError,
    IdempotencyConflictError,
    IntegrityLocation,
    IntegrityReason,
    LedgerError,
    LedgerIntegrityError,
    LedgerUnavailableError,
)
from agent_context_engine.store.sqlite_ledger import (
    SQLiteEventLedger,
    _event_fields,
    _required_identifier,
)


class PostgresEventLedger:
    """Deployment-shared ledger with serialized per-namespace append transactions.

    PostgreSQL is the durable source of truth. Every read verifies the selected namespace's
    canonical chain and persisted head before returning data.
    """

    def __init__(
        self,
        dsn: str,
        *,
        epoch_id: str = "epoch-1",
        initialize_schema: bool = True,
    ) -> None:
        if not isinstance(dsn, str) or not dsn.strip():
            raise ValueError("PostgreSQL ledger DSN must be non-empty")
        self._dsn = dsn
        self._epoch_id = _required_identifier(epoch_id, field="epoch_id")
        if not isinstance(initialize_schema, bool):
            raise TypeError("initialize_schema must be a bool")
        self._lock = RLock()
        self._trusted_heads: dict[str, tuple[int, str]] = {}
        self._closed = False
        try:
            self._driver: Any = importlib.import_module("psycopg")
        except ImportError as exc:
            raise RuntimeError(
                "PostgreSQL support requires the agent-context-engine[postgres] extra"
            ) from exc
        if initialize_schema:
            self._initialize_schema()

    def _initialize_schema(self) -> None:
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS agent_context_active_epochs (
                        namespace VARCHAR(512) PRIMARY KEY,
                        epoch_id VARCHAR(512) NOT NULL
                    )
                    """
                )
                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS agent_context_ledger_events (
                        namespace VARCHAR(512) NOT NULL,
                        epoch_id VARCHAR(512) NOT NULL,
                        position BIGINT NOT NULL CHECK (position > 0),
                        event_id VARCHAR(512) NOT NULL,
                        idempotency_key VARCHAR(512) NOT NULL,
                        canonical_bytes BYTEA NOT NULL,
                        previous_hash CHAR(64) NOT NULL,
                        event_hash CHAR(64) NOT NULL,
                        PRIMARY KEY (namespace, epoch_id, position),
                        UNIQUE (namespace, epoch_id, event_id),
                        UNIQUE (namespace, idempotency_key)
                    )
                    """
                )
                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS agent_context_ledger_heads (
                        namespace VARCHAR(512) NOT NULL,
                        epoch_id VARCHAR(512) NOT NULL,
                        position BIGINT NOT NULL CHECK (position > 0),
                        event_hash CHAR(64) NOT NULL,
                        PRIMARY KEY (namespace, epoch_id)
                    )
                    """
                )
        except self._driver.Error:
            self._closed = True
            raise LedgerUnavailableError("initialize") from None

    @property
    def epoch_id(self) -> str:
        return self._epoch_id

    def append(self, event: EventEnvelope, *, idempotency_key: str) -> StoredEvent:
        if not isinstance(event, EventEnvelope):
            raise TypeError("event must be an EventEnvelope")
        key = _required_identifier(idempotency_key, field="idempotency_key")
        canonical_bytes = canonical_serialize(event)
        with self._lock, self._transaction("append") as connection:  # noqa: SIM117
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (event.namespace,),
                )
                cursor.execute(
                    """
                    INSERT INTO agent_context_active_epochs (namespace, epoch_id)
                    VALUES (%s, %s)
                    ON CONFLICT (namespace) DO NOTHING
                    """,
                    (event.namespace, self._epoch_id),
                )
                cursor.execute(
                    """
                    SELECT epoch_id FROM agent_context_active_epochs
                    WHERE namespace = %s
                    """,
                    (event.namespace,),
                )
                active = cursor.fetchone()
                if active is None:
                    raise LedgerIntegrityError(
                        IntegrityReason.HEAD_MISMATCH,
                        IntegrityLocation(event.namespace, self._epoch_id),
                        "active epoch row disappeared during append",
                    )
                if active[0] != self._epoch_id:
                    raise EpochConflictError(event.namespace, str(active[0]), self._epoch_id)

                trusted_head = self._append_head(cursor, event.namespace)
                cursor.execute(
                    """
                    SELECT namespace, epoch_id, position, event_id, canonical_bytes,
                           previous_hash, event_hash
                    FROM agent_context_ledger_events
                    WHERE namespace = %s AND idempotency_key = %s
                    """,
                    (event.namespace, key),
                )
                existing = cursor.fetchone()
                if existing is not None:
                    stored = self._stored_event_from_row(existing, event.namespace)
                    if canonical_serialize(stored) != canonical_bytes:
                        raise IdempotencyConflictError(event.namespace, key)
                    return stored

                cursor.execute(
                    """
                    SELECT 1 FROM agent_context_ledger_events
                    WHERE namespace = %s AND epoch_id = %s AND event_id = %s
                    """,
                    (event.namespace, self._epoch_id, event.id),
                )
                if cursor.fetchone() is not None:
                    raise DuplicateEventError(event.namespace, self._epoch_id, event.id)
                position = 1 if trusted_head is None else trusted_head[0] + 1
                previous_hash = GENESIS_HASH if trusted_head is None else trusted_head[1]
                event_hash = compute_event_hash(event, previous_hash)
                cursor.execute(
                    """
                    INSERT INTO agent_context_ledger_events (
                        namespace, epoch_id, position, event_id, idempotency_key,
                        canonical_bytes, previous_hash, event_hash
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        event.namespace,
                        self._epoch_id,
                        position,
                        event.id,
                        key,
                        canonical_bytes,
                        previous_hash,
                        event_hash,
                    ),
                )
                if cursor.rowcount != 1:
                    raise LedgerIntegrityError(
                        IntegrityReason.WRITE_MISMATCH,
                        IntegrityLocation(
                            event.namespace,
                            self._epoch_id,
                            position,
                            event.id,
                        ),
                        "event insert did not write exactly one row",
                    )
                cursor.execute(
                    """
                    INSERT INTO agent_context_ledger_heads (
                        namespace, epoch_id, position, event_hash
                    ) VALUES (%s, %s, %s, %s)
                    ON CONFLICT (namespace, epoch_id) DO UPDATE SET
                        position = EXCLUDED.position,
                        event_hash = EXCLUDED.event_hash
                    """,
                    (event.namespace, self._epoch_id, position, event_hash),
                )
                self._trusted_heads[event.namespace] = (position, event_hash)
                return StoredEvent(
                    **_event_fields(event),
                    epoch_id=self._epoch_id,
                    position=position,
                    previous_hash=previous_hash,
                    event_hash=event_hash,
                )

    def get(self, *, namespace: str, event_id: str) -> StoredEvent:
        resolved_namespace = _required_identifier(namespace, field="namespace")
        resolved_event_id = _required_identifier(event_id, field="event_id")
        events = tuple(self.replay(namespace=resolved_namespace))
        for event in events:
            if event.id == resolved_event_id:
                return event
        raise EventNotFoundError(resolved_namespace, resolved_event_id)

    def replay(self, *, namespace: str) -> Iterator[StoredEvent]:
        resolved_namespace = _required_identifier(namespace, field="namespace")
        with self._transaction("replay") as connection, connection.cursor() as cursor:
            events = self._verified_events(cursor, resolved_namespace)
        return iter(events)

    def replay_from(
        self,
        *,
        namespace: str,
        after_position: int,
        previous_hash: str,
    ) -> tuple[StoredEvent, ...]:
        resolved_namespace = _required_identifier(namespace, field="namespace")
        if not isinstance(after_position, int) or isinstance(after_position, bool):
            raise TypeError("after_position must be an integer")
        if after_position < 0:
            raise ValueError("after_position must not be negative")
        if not isinstance(previous_hash, str) or len(previous_hash) != 64:
            raise ValueError("previous_hash must be a SHA-256 hex digest")
        try:
            bytes.fromhex(previous_hash)
        except ValueError:
            raise ValueError("previous_hash must be a SHA-256 hex digest") from None

        with self._transaction("replay_from") as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT epoch_id FROM agent_context_active_epochs WHERE namespace = %s",
                (resolved_namespace,),
            )
            active = cursor.fetchone()
            cursor.execute(
                """
                SELECT position, event_hash FROM agent_context_ledger_heads
                WHERE namespace = %s AND epoch_id = %s
                """,
                (resolved_namespace, self._epoch_id),
            )
            head = cursor.fetchone()
            if active is None:
                if after_position != 0 or previous_hash != GENESIS_HASH or head is not None:
                    raise LedgerIntegrityError(
                        IntegrityReason.HEAD_MISMATCH,
                        IntegrityLocation(resolved_namespace, self._epoch_id),
                        "projection checkpoint does not match an empty ledger",
                    )
                return ()
            if active[0] != self._epoch_id:
                raise EpochConflictError(resolved_namespace, str(active[0]), self._epoch_id)
            if head is None:
                raise LedgerIntegrityError(
                    IntegrityReason.HEAD_MISMATCH,
                    IntegrityLocation(resolved_namespace, self._epoch_id),
                    "active epoch is missing its ledger head",
                )
            head_position = int(head[0])
            if after_position > head_position:
                raise LedgerIntegrityError(
                    IntegrityReason.HEAD_MISMATCH,
                    IntegrityLocation(resolved_namespace, self._epoch_id, after_position),
                    "projection checkpoint is ahead of the ledger head",
                )
            if after_position == 0:
                if previous_hash != GENESIS_HASH:
                    raise LedgerIntegrityError(
                        IntegrityReason.PREDECESSOR_MISMATCH,
                        IntegrityLocation(resolved_namespace, self._epoch_id),
                        "initial projection checkpoint is not the genesis hash",
                    )
            else:
                cursor.execute(
                    """
                    SELECT event_hash FROM agent_context_ledger_events
                    WHERE namespace = %s AND epoch_id = %s AND position = %s
                    """,
                    (resolved_namespace, self._epoch_id, after_position),
                )
                checkpoint = cursor.fetchone()
                if checkpoint is None or checkpoint[0] != previous_hash:
                    raise LedgerIntegrityError(
                        IntegrityReason.PREDECESSOR_MISMATCH,
                        IntegrityLocation(resolved_namespace, self._epoch_id, after_position),
                        "projection checkpoint does not match the canonical ledger row",
                    )
            cursor.execute(
                """
                SELECT namespace, epoch_id, position, event_id, canonical_bytes,
                       previous_hash, event_hash
                FROM agent_context_ledger_events
                WHERE namespace = %s AND epoch_id = %s AND position > %s
                ORDER BY position ASC
                """,
                (resolved_namespace, self._epoch_id, after_position),
            )
            rows = cursor.fetchall()
            verified: list[StoredEvent] = []
            running_hash = previous_hash
            for expected_position, row in enumerate(rows, start=after_position + 1):
                location = IntegrityLocation(
                    resolved_namespace,
                    self._epoch_id,
                    int(row[2]),
                    str(row[3]),
                )
                if int(row[2]) != expected_position:
                    raise LedgerIntegrityError(
                        IntegrityReason.POSITION_GAP,
                        location,
                        f"expected position {expected_position}",
                    )
                if row[5] != running_hash:
                    raise LedgerIntegrityError(
                        IntegrityReason.PREDECESSOR_MISMATCH,
                        location,
                        "stored predecessor does not match the verified suffix",
                    )
                stored = self._stored_event_from_row(row, resolved_namespace)
                verified.append(stored)
                running_hash = stored.event_hash
            if head_position != after_position + len(verified) or head[1] != running_hash:
                raise LedgerIntegrityError(
                    IntegrityReason.HEAD_MISMATCH,
                    IntegrityLocation(resolved_namespace, self._epoch_id, head_position),
                    "ledger suffix does not terminate at the persisted head",
                )
            self._trusted_heads[resolved_namespace] = (head_position, running_hash)
            return tuple(verified)

    def verify(self, *, namespace: str) -> bool:
        tuple(self.replay(namespace=namespace))
        return True

    def close(self) -> None:
        with self._lock:
            self._trusted_heads.clear()
            self._closed = True

    def __enter__(self) -> PostgresEventLedger:
        self._require_open()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _connect(self) -> Any:
        return self._driver.connect(self._dsn, connect_timeout=5)

    @contextmanager
    def _transaction(self, operation: str) -> Iterator[Any]:
        self._require_open()
        try:
            with self._connect() as connection:
                yield connection
        except LedgerError:
            raise
        except self._driver.Error:
            raise LedgerUnavailableError(operation) from None

    def _verified_events(
        self,
        cursor: Any,
        namespace: str,
        *,
        allow_empty_active: bool = False,
    ) -> tuple[StoredEvent, ...]:
        cursor.execute(
            "SELECT epoch_id FROM agent_context_active_epochs WHERE namespace = %s",
            (namespace,),
        )
        active = cursor.fetchone()
        if active is not None and active[0] != self._epoch_id:
            raise EpochConflictError(namespace, str(active[0]), self._epoch_id)
        cursor.execute(
            """
            SELECT namespace, epoch_id, position, event_id, canonical_bytes,
                   previous_hash, event_hash
            FROM agent_context_ledger_events
            WHERE namespace = %s AND epoch_id = %s
            ORDER BY position ASC
            """,
            (namespace, self._epoch_id),
        )
        rows = cursor.fetchall()
        cursor.execute(
            """
            SELECT position, event_hash FROM agent_context_ledger_heads
            WHERE namespace = %s AND epoch_id = %s
            """,
            (namespace, self._epoch_id),
        )
        head = cursor.fetchone()

        previous_hash = GENESIS_HASH
        verified: list[StoredEvent] = []
        for expected_position, row in enumerate(rows, start=1):
            location = IntegrityLocation(
                namespace,
                self._epoch_id,
                int(row[2]),
                str(row[3]),
            )
            if row[0] != namespace or row[1] != self._epoch_id:
                raise LedgerIntegrityError(
                    IntegrityReason.SCOPE_MISMATCH,
                    location,
                    "stored row does not match the requested chain scope",
                )
            if int(row[2]) != expected_position:
                raise LedgerIntegrityError(
                    IntegrityReason.POSITION_GAP,
                    location,
                    f"expected position {expected_position}",
                )
            if row[5] != previous_hash:
                raise LedgerIntegrityError(
                    IntegrityReason.PREDECESSOR_MISMATCH,
                    location,
                    "stored predecessor does not match the verified prior event",
                )
            stored = self._stored_event_from_row(row, namespace)
            verified.append(stored)
            previous_hash = stored.event_hash

        if not verified and (head is not None or (active is not None and not allow_empty_active)):
            raise LedgerIntegrityError(
                IntegrityReason.HEAD_MISMATCH,
                IntegrityLocation(namespace, self._epoch_id),
                "ledger metadata exists without event rows",
            )
        if verified and (head is None or int(head[0]) != len(verified) or head[1] != previous_hash):
            raise LedgerIntegrityError(
                IntegrityReason.HEAD_MISMATCH,
                IntegrityLocation(namespace, self._epoch_id, len(verified), verified[-1].id),
                "persisted chain head does not match the verified final event",
            )
        return tuple(verified)

    def _append_head(self, cursor: Any, namespace: str) -> tuple[int, str] | None:
        cursor.execute(
            """
            SELECT position, event_hash FROM agent_context_ledger_heads
            WHERE namespace = %s AND epoch_id = %s
            """,
            (namespace, self._epoch_id),
        )
        head = cursor.fetchone()
        trusted = self._trusted_heads.get(namespace)
        if head is not None and trusted == (int(head[0]), str(head[1])):
            return trusted
        verified = self._verified_events(cursor, namespace, allow_empty_active=True)
        if not verified:
            self._trusted_heads.pop(namespace, None)
            return None
        resolved = (verified[-1].position, verified[-1].event_hash)
        self._trusted_heads[namespace] = resolved
        return resolved

    def _stored_event_from_row(self, row: Any, namespace: str) -> StoredEvent:
        location = IntegrityLocation(namespace, self._epoch_id, int(row[2]), str(row[3]))
        event = self._event_from_canonical(bytes(row[4]), location)
        if event.id != row[3]:
            raise LedgerIntegrityError(
                IntegrityReason.EVENT_ID_MISMATCH,
                location,
                "indexed event ID differs from canonical event bytes",
            )
        if event.namespace != namespace or row[0] != namespace or row[1] != self._epoch_id:
            raise LedgerIntegrityError(
                IntegrityReason.SCOPE_MISMATCH,
                location,
                "stored event does not match the requested chain scope",
            )
        previous_hash = str(row[5])
        expected_hash = compute_event_hash(event, previous_hash)
        if row[6] != expected_hash:
            raise LedgerIntegrityError(
                IntegrityReason.HASH_MISMATCH,
                location,
                "stored event hash differs from the recomputed hash",
            )
        return StoredEvent(
            **_event_fields(event),
            epoch_id=self._epoch_id,
            position=int(row[2]),
            previous_hash=previous_hash,
            event_hash=expected_hash,
        )

    @staticmethod
    def _event_from_canonical(canonical_bytes: bytes, location: IntegrityLocation) -> EventEnvelope:
        # Keep the exact canonical decoder shared with the reference implementation.
        return SQLiteEventLedger._event_from_canonical(canonical_bytes, location)

    def _require_open(self) -> None:
        if self._closed:
            raise LedgerUnavailableError("closed")
