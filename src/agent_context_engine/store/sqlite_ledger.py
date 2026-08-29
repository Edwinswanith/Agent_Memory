"""SQLite reference implementation of the canonical event ledger."""

from __future__ import annotations

import json
import sqlite3
import time
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from threading import RLock
from typing import Any

from agent_context_engine.codec.events import (
    DOMAIN_SEPARATOR,
    GENESIS_HASH,
    canonical_serialize,
    compute_event_hash,
)
from agent_context_engine.domain.events import (
    MAX_CANONICAL_EVENT_BYTES,
    MAX_IDENTIFIER_LENGTH,
    EventEnvelope,
    SourceType,
    StoredEvent,
)
from agent_context_engine.errors import (
    DuplicateEventError,
    EpochConflictError,
    EventNotFoundError,
    IdempotencyConflictError,
    IntegrityLocation,
    IntegrityReason,
    LedgerIntegrityError,
    LedgerUnavailableError,
)

_EVENT_SELECT = """
    SELECT namespace, epoch_id, position, event_id, canonical_bytes,
           previous_hash, event_hash
    FROM ledger_events
"""

MIN_SQLITE_VERSION = (3, 37, 0)
# Keep identifier preflight equivalent to the NFC-normalized domain bound.
_MAX_CANONICAL_DECOMPOSITION_CODEPOINTS = 4
_SQLITE_BUSY_TIMEOUT_SECONDS = 30.0
_BOOTSTRAP_RETRY_INITIAL_SECONDS = 0.001
_BOOTSTRAP_RETRY_MAX_SECONDS = 0.05
_REQUIRED_TABLES = frozenset({"active_epochs", "ledger_events", "ledger_heads"})
_EXPECTED_COLUMNS = {
    "ledger_events": (
        ("namespace", "TEXT", 1, None, 1, 0),
        ("epoch_id", "TEXT", 1, None, 2, 0),
        ("position", "INTEGER", 1, None, 3, 0),
        ("event_id", "TEXT", 1, None, 0, 0),
        ("idempotency_key", "TEXT", 1, None, 0, 0),
        ("canonical_bytes", "BLOB", 1, None, 0, 0),
        ("previous_hash", "TEXT", 1, None, 0, 0),
        ("event_hash", "TEXT", 1, None, 0, 0),
    ),
    "ledger_heads": (
        ("namespace", "TEXT", 1, None, 1, 0),
        ("epoch_id", "TEXT", 1, None, 2, 0),
        ("position", "INTEGER", 1, None, 0, 0),
        ("event_hash", "TEXT", 1, None, 0, 0),
    ),
    "active_epochs": (
        ("namespace", "TEXT", 1, None, 1, 0),
        ("epoch_id", "TEXT", 1, None, 0, 0),
    ),
}
_EXPECTED_UNIQUE_INDEXES = {
    "ledger_events": (
        ("namespace", "epoch_id", "event_id"),
        ("namespace", "epoch_id", "position"),
        ("namespace", "idempotency_key"),
    ),
    "ledger_heads": (("namespace", "epoch_id"),),
    "active_epochs": (("namespace",),),
}
_EXPECTED_COMPACT_TABLE_SQL = {
    "ledger_events": "".join(
        """
        CREATE TABLE ledger_events (
            namespace TEXT NOT NULL,
            epoch_id TEXT NOT NULL,
            position INTEGER NOT NULL CHECK (position > 0),
            event_id TEXT NOT NULL,
            idempotency_key TEXT NOT NULL,
            canonical_bytes BLOB NOT NULL,
            previous_hash TEXT NOT NULL,
            event_hash TEXT NOT NULL,
            PRIMARY KEY (namespace, epoch_id, position),
            UNIQUE (namespace, epoch_id, event_id),
            UNIQUE (namespace, idempotency_key)
        ) STRICT
        """.lower().split()
    ),
    "ledger_heads": "".join(
        """
        CREATE TABLE ledger_heads (
            namespace TEXT NOT NULL,
            epoch_id TEXT NOT NULL,
            position INTEGER NOT NULL CHECK (position > 0),
            event_hash TEXT NOT NULL,
            PRIMARY KEY (namespace, epoch_id)
        ) STRICT
        """.lower().split()
    ),
    "active_epochs": "".join(
        """
        CREATE TABLE active_epochs (
            namespace TEXT PRIMARY KEY,
            epoch_id TEXT NOT NULL
        ) STRICT
        """.lower().split()
    ),
}


@dataclass(frozen=True, slots=True)
class _TrustedHead:
    """A head fully verified by this connection at one external data version."""

    position: int
    event_hash: str
    data_version: int


class SQLiteEventLedger:
    """A deterministic SQLite ledger for trusted-boundary append operations.

    The caller is responsible for resolving authenticated identity, namespace, and
    source type. This storage adapter must not be exposed directly to model output
    or an untrusted request body.
    """

    def __init__(
        self,
        path: str | Path,
        *,
        epoch_id: str = "epoch-1",
    ) -> None:
        self._path = str(path)
        self._epoch_id = _required_identifier(epoch_id, field="epoch_id")
        self._lock = RLock()
        self._closed = True
        connection: sqlite3.Connection | None = None
        try:
            if sqlite3.sqlite_version_info < MIN_SQLITE_VERSION:
                raise sqlite3.NotSupportedError("SQLite 3.37 or newer is required")
            connection = sqlite3.connect(
                self._path,
                isolation_level=None,
                check_same_thread=False,
                timeout=_SQLITE_BUSY_TIMEOUT_SECONDS,
            )
            connection.row_factory = sqlite3.Row
            self._connection = connection
            self._trusted_heads: dict[str, _TrustedHead] = {}
            self._trusted_schema_version: int | None = None
            self._closed = False
            self._configure()
            self._create_schema()
        except BaseException as error:
            if connection is not None:
                with suppress(sqlite3.DatabaseError):
                    connection.close()
            self._closed = True
            if isinstance(error, (sqlite3.DatabaseError, ValueError)):
                raise LedgerUnavailableError("initialize", path=self._path) from None
            raise

    @property
    def epoch_id(self) -> str:
        """Return the immutable chain epoch used by this ledger instance."""

        return self._epoch_id

    def append(self, event: EventEnvelope, *, idempotency_key: str) -> StoredEvent:
        """Append once or return the original append for an identical retry."""

        if not isinstance(event, EventEnvelope):
            raise TypeError("event must be an EventEnvelope")
        key = _required_identifier(idempotency_key, field="idempotency_key")
        canonical_bytes = canonical_serialize(event)

        next_trusted_head: _TrustedHead
        with self._write_transaction() as connection:
            verified_head, data_version = self._append_head(connection, event.namespace)
            self._require_active_epoch(connection, event.namespace, establish=True)
            existing = connection.execute(
                f"{_EVENT_SELECT} WHERE namespace = ? AND idempotency_key = ?",
                (event.namespace, key),
            ).fetchone()
            if existing is not None:
                stored_existing = self._stored_event_from_row(existing, event.namespace)
                if canonical_serialize(stored_existing) != canonical_bytes:
                    raise IdempotencyConflictError(event.namespace, key)
                if verified_head is None:
                    raise LedgerIntegrityError(
                        IntegrityReason.HEAD_MISMATCH,
                        IntegrityLocation(namespace=event.namespace, epoch_id=self._epoch_id),
                        "idempotent event exists without a verified chain head",
                    )
                result = stored_existing
                next_trusted_head = _TrustedHead(
                    verified_head.position,
                    verified_head.event_hash,
                    data_version,
                )
            else:
                position = 1 if verified_head is None else verified_head.position + 1
                previous_hash = GENESIS_HASH if verified_head is None else verified_head.event_hash
                event_hash = compute_event_hash(event, previous_hash)

                try:
                    insert_result = connection.execute(
                        """
                        INSERT INTO ledger_events (
                            namespace, epoch_id, position, event_id, idempotency_key,
                            canonical_bytes, previous_hash, event_hash
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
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
                except sqlite3.IntegrityError:
                    raise DuplicateEventError(
                        event.namespace,
                        self._epoch_id,
                        event.id,
                    ) from None
                if insert_result.rowcount != 1:
                    raise LedgerIntegrityError(
                        IntegrityReason.WRITE_MISMATCH,
                        IntegrityLocation(
                            namespace=event.namespace,
                            epoch_id=self._epoch_id,
                            position=position,
                            event_id=event.id,
                        ),
                        "event insert did not write exactly one row",
                    )
                connection.execute(
                    """
                    INSERT INTO ledger_heads (namespace, epoch_id, position, event_hash)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(namespace, epoch_id) DO UPDATE SET
                        position = excluded.position,
                        event_hash = excluded.event_hash
                    """,
                    (event.namespace, self._epoch_id, position, event_hash),
                )
                result = StoredEvent(
                    **_event_fields(event),
                    epoch_id=self._epoch_id,
                    position=position,
                    previous_hash=previous_hash,
                    event_hash=event_hash,
                )
                next_trusted_head = _TrustedHead(position, event_hash, data_version)

        self._trusted_heads[event.namespace] = next_trusted_head
        return result

    def get(self, *, namespace: str, event_id: str) -> StoredEvent:
        """Load an event only from the exact namespace and configured epoch."""

        resolved_namespace = _required_identifier(namespace, field="namespace")
        resolved_event_id = _required_identifier(event_id, field="event_id")
        with self._read_transaction(operation="get") as connection:
            events = self._verified_events(connection, resolved_namespace)
        for event in events:
            if event.id == resolved_event_id:
                return event
        raise EventNotFoundError()

    def replay(self, *, namespace: str) -> Iterator[StoredEvent]:
        """Yield a verified snapshot in append order."""

        resolved_namespace = _required_identifier(namespace, field="namespace")
        with self._read_transaction(operation="replay") as connection:
            events = self._verified_events(connection, resolved_namespace)
        return iter(events)

    def replay_from(
        self,
        *,
        namespace: str,
        after_position: int,
        previous_hash: str,
    ) -> tuple[StoredEvent, ...]:
        """Verify and return only the suffix after a persisted projection checkpoint.

        The checkpoint row and ledger head are validated. Call :meth:`verify` when a
        genesis-to-head historical audit is required.
        """

        resolved_namespace = _required_identifier(namespace, field="namespace")
        if not isinstance(after_position, int) or isinstance(after_position, bool):
            raise TypeError("after_position must be an integer")
        if after_position < 0:
            raise ValueError("after_position must not be negative")
        if not isinstance(previous_hash, str):
            raise TypeError("previous_hash must be a string")
        if len(previous_hash) != 64:
            raise ValueError("previous_hash must be a SHA-256 hex digest")
        try:
            bytes.fromhex(previous_hash)
        except ValueError:
            raise ValueError("previous_hash must be a SHA-256 hex digest") from None

        with self._read_transaction(operation="replay_from") as connection:
            has_active_epoch = self._require_active_epoch(
                connection,
                resolved_namespace,
                establish=False,
            )
            head = connection.execute(
                """
                SELECT position, event_hash FROM ledger_heads
                WHERE namespace = ? AND epoch_id = ?
                """,
                (resolved_namespace, self._epoch_id),
            ).fetchone()
            if not has_active_epoch:
                if after_position != 0 or previous_hash != GENESIS_HASH or head is not None:
                    raise LedgerIntegrityError(
                        IntegrityReason.HEAD_MISMATCH,
                        IntegrityLocation(resolved_namespace, self._epoch_id),
                        "projection checkpoint does not match an empty ledger",
                    )
                return ()
            if head is None:
                raise LedgerIntegrityError(
                    IntegrityReason.HEAD_MISMATCH,
                    IntegrityLocation(resolved_namespace, self._epoch_id),
                    "active epoch is missing its ledger head",
                )
            head_position = int(head["position"])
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
                checkpoint = connection.execute(
                    """
                    SELECT event_hash FROM ledger_events
                    WHERE namespace = ? AND epoch_id = ? AND position = ?
                    """,
                    (resolved_namespace, self._epoch_id, after_position),
                ).fetchone()
                if checkpoint is None or str(checkpoint["event_hash"]) != previous_hash:
                    raise LedgerIntegrityError(
                        IntegrityReason.PREDECESSOR_MISMATCH,
                        IntegrityLocation(resolved_namespace, self._epoch_id, after_position),
                        "projection checkpoint does not match the canonical ledger row",
                    )

            rows = connection.execute(
                f"""
                {_EVENT_SELECT}
                WHERE namespace = ? AND epoch_id = ? AND position > ?
                ORDER BY position ASC
                """,
                (resolved_namespace, self._epoch_id, after_position),
            ).fetchall()
            verified: list[StoredEvent] = []
            running_hash = previous_hash
            for expected_position, row in enumerate(rows, start=after_position + 1):
                location = IntegrityLocation(
                    namespace=resolved_namespace,
                    epoch_id=self._epoch_id,
                    position=int(row["position"]),
                    event_id=str(row["event_id"]),
                )
                if int(row["position"]) != expected_position:
                    raise LedgerIntegrityError(
                        IntegrityReason.POSITION_GAP,
                        location,
                        f"expected position {expected_position}",
                    )
                if str(row["previous_hash"]) != running_hash:
                    raise LedgerIntegrityError(
                        IntegrityReason.PREDECESSOR_MISMATCH,
                        location,
                        "stored predecessor does not match the verified suffix",
                    )
                stored = self._stored_event_from_row(row, resolved_namespace)
                verified.append(stored)
                running_hash = stored.event_hash

            if head_position != after_position + len(verified) or str(head["event_hash"]) != (
                running_hash
            ):
                raise LedgerIntegrityError(
                    IntegrityReason.HEAD_MISMATCH,
                    IntegrityLocation(resolved_namespace, self._epoch_id, head_position),
                    "ledger suffix does not terminate at the persisted head",
                )
        return tuple(verified)

    def verify(self, *, namespace: str) -> bool:
        """Verify every chain and head invariant for one exact scope."""

        resolved_namespace = _required_identifier(namespace, field="namespace")
        with self._read_transaction(operation="verify") as connection:
            self._verified_events(connection, resolved_namespace)
        return True

    def close(self) -> None:
        """Close the underlying connection. Repeated calls are safe."""

        with self._lock:
            if not self._closed:
                self._connection.close()
                self._trusted_heads.clear()
                self._closed = True

    def __enter__(self) -> SQLiteEventLedger:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def __del__(self) -> None:
        """Best-effort cleanup for callers that abandon an open ledger instance."""

        with suppress(AttributeError, sqlite3.DatabaseError):
            self.close()

    def _configure(self) -> None:
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute(
            f"PRAGMA busy_timeout = {int(_SQLITE_BUSY_TIMEOUT_SECONDS * 1000)}"
        )
        self._execute_bootstrap_with_retry("PRAGMA journal_mode = WAL")
        self._connection.execute(
            f"PRAGMA busy_timeout = {int(_SQLITE_BUSY_TIMEOUT_SECONDS * 1000)}"
        )
        self._connection.execute("PRAGMA synchronous = FULL")

    def _execute_bootstrap_with_retry(self, sql: str) -> sqlite3.Cursor:
        """Retry only SQLite's explicit transient lock outcomes during bootstrap."""

        deadline = time.monotonic() + _SQLITE_BUSY_TIMEOUT_SECONDS
        retry_delay = _BOOTSTRAP_RETRY_INITIAL_SECONDS
        while True:
            remaining = max(0.0, deadline - time.monotonic())
            self._connection.execute(f"PRAGMA busy_timeout = {int(remaining * 1000)}")
            try:
                return self._connection.execute(sql)
            except sqlite3.OperationalError as error:
                if not _is_transient_lock(error):
                    raise
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise
                time.sleep(min(retry_delay, remaining))
                retry_delay = min(retry_delay * 2, _BOOTSTRAP_RETRY_MAX_SECONDS)

    def _create_schema(self) -> None:
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            existing_rows = self._connection.execute(
                """
                SELECT name, type
                FROM sqlite_master
                WHERE name IN ('ledger_events', 'ledger_heads', 'active_epochs')
                """
            ).fetchall()
            existing_tables = {str(row["name"]) for row in existing_rows if row["type"] == "table"}
            if existing_rows and existing_tables != _REQUIRED_TABLES:
                raise ValueError("ledger schema is incomplete or uses incompatible objects")

            if not existing_rows:
                self._connection.execute(
                    """
                    CREATE TABLE ledger_events (
                        namespace TEXT NOT NULL,
                        epoch_id TEXT NOT NULL,
                        position INTEGER NOT NULL CHECK (position > 0),
                        event_id TEXT NOT NULL,
                        idempotency_key TEXT NOT NULL,
                        canonical_bytes BLOB NOT NULL,
                        previous_hash TEXT NOT NULL,
                        event_hash TEXT NOT NULL,
                        PRIMARY KEY (namespace, epoch_id, position),
                        UNIQUE (namespace, epoch_id, event_id),
                        UNIQUE (namespace, idempotency_key)
                    ) STRICT
                    """
                )
                self._connection.execute(
                    """
                    CREATE TABLE ledger_heads (
                        namespace TEXT NOT NULL,
                        epoch_id TEXT NOT NULL,
                        position INTEGER NOT NULL CHECK (position > 0),
                        event_hash TEXT NOT NULL,
                        PRIMARY KEY (namespace, epoch_id)
                    ) STRICT
                    """
                )
                self._connection.execute(
                    """
                    CREATE TABLE active_epochs (
                        namespace TEXT PRIMARY KEY,
                        epoch_id TEXT NOT NULL
                    ) STRICT
                    """
                )
            self._validate_schema()
            self._connection.commit()
            schema_row = self._connection.execute("PRAGMA schema_version").fetchone()
            self._trusted_schema_version = int(_first_value(schema_row))
        except BaseException:
            self._connection.rollback()
            raise

    def _validate_schema(self) -> None:
        """Fail closed unless existing tables preserve the exact ledger invariants."""

        table_rows = {
            str(row["name"]): row
            for row in self._connection.execute("PRAGMA table_list").fetchall()
            if row["name"] in _REQUIRED_TABLES
        }
        if set(table_rows) != _REQUIRED_TABLES:
            raise ValueError("ledger schema is incomplete")

        trigger_count = int(
            self._connection.execute(
                """
                SELECT COUNT(*) AS trigger_count
                FROM sqlite_master
                WHERE type = 'trigger'
                  AND tbl_name IN ('ledger_events', 'ledger_heads', 'active_epochs')
                """
            ).fetchone()["trigger_count"]
        )
        if trigger_count:
            raise ValueError("ledger schema contains unsupported triggers")

        for table in sorted(_REQUIRED_TABLES):
            table_row = table_rows[table]
            if (
                table_row["type"] != "table"
                or int(table_row["strict"]) != 1
                or int(table_row["wr"]) != 0
            ):
                raise ValueError("ledger tables must be strict rowid tables")

            columns = tuple(
                (
                    str(row["name"]),
                    str(row["type"]),
                    int(row["notnull"]),
                    row["dflt_value"],
                    int(row["pk"]),
                    int(row["hidden"]),
                )
                for row in self._connection.execute(f'PRAGMA table_xinfo("{table}")')
            )
            if columns != _EXPECTED_COLUMNS[table]:
                raise ValueError("ledger table columns are incompatible")

            foreign_keys = self._connection.execute(
                f'PRAGMA foreign_key_list("{table}")'
            ).fetchall()
            if foreign_keys:
                raise ValueError("ledger tables must not add foreign-key semantics")

            unique_indexes: list[tuple[str, ...]] = []
            for index in self._connection.execute(f'PRAGMA index_list("{table}")').fetchall():
                if not bool(index["unique"]):
                    continue
                if bool(index["partial"]):
                    raise ValueError("ledger unique indexes must not be partial")
                key_columns: list[str] = []
                for column in self._connection.execute(
                    f'PRAGMA index_xinfo("{index["name"]}")'
                ).fetchall():
                    if not bool(column["key"]):
                        continue
                    if column["name"] is None or column["coll"] != "BINARY" or bool(column["desc"]):
                        raise ValueError("ledger unique indexes use incompatible semantics")
                    key_columns.append(str(column["name"]))
                unique_indexes.append(tuple(key_columns))
            if tuple(sorted(unique_indexes)) != tuple(sorted(_EXPECTED_UNIQUE_INDEXES[table])):
                raise ValueError("ledger uniqueness constraints are incompatible")

            schema_sql_row = self._connection.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
                (table,),
            ).fetchone()
            schema_sql = "" if schema_sql_row is None else str(schema_sql_row["sql"])
            compact_sql = "".join(schema_sql.lower().split())
            if "--" in schema_sql or "/*" in schema_sql:
                raise ValueError("ledger schema comments are unsupported")
            expected_checks = 1 if table in {"ledger_events", "ledger_heads"} else 0
            if compact_sql.count("check(") != expected_checks:
                raise ValueError("ledger check constraints are incompatible")
            if expected_checks and "check(position>0)" not in compact_sql:
                raise ValueError("ledger position constraint is incompatible")
            if compact_sql != _EXPECTED_COMPACT_TABLE_SQL[table]:
                raise ValueError("ledger table definition is incompatible")

    @contextmanager
    def _write_transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._require_open()
            try:
                self._connection.execute("BEGIN IMMEDIATE")
                self._require_compatible_schema(operation="append")
                yield self._connection
                self._connection.commit()
            except (IdempotencyConflictError, DuplicateEventError):
                self._connection.rollback()
                raise
            except sqlite3.DatabaseError:
                self._connection.rollback()
                raise LedgerUnavailableError("append", path=self._path) from None
            except Exception:
                self._connection.rollback()
                raise
            except BaseException:
                self._connection.rollback()
                raise

    @contextmanager
    def _read_transaction(self, *, operation: str) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._require_open()
            try:
                self._connection.execute("BEGIN")
                self._require_compatible_schema(operation=operation)
                yield self._connection
                self._connection.commit()
            except sqlite3.DatabaseError:
                self._connection.rollback()
                raise LedgerUnavailableError(operation, path=self._path) from None
            except Exception:
                self._connection.rollback()
                raise
            except BaseException:
                self._connection.rollback()
                raise

    def _require_open(self) -> None:
        if self._closed:
            raise LedgerUnavailableError("operate", path=self._path)

    def _require_compatible_schema(self, *, operation: str) -> None:
        try:
            schema_row = self._connection.execute("PRAGMA schema_version").fetchone()
            schema_version = int(_first_value(schema_row))
            if schema_version == self._trusted_schema_version:
                return
            self._validate_schema()
            self._trusted_schema_version = schema_version
        except (sqlite3.DatabaseError, ValueError):
            raise LedgerUnavailableError(operation, path=self._path) from None

    def _require_active_epoch(
        self,
        connection: sqlite3.Connection,
        namespace: str,
        *,
        establish: bool,
    ) -> bool:
        """Require this instance to own the namespace's single active epoch."""

        row = connection.execute(
            "SELECT epoch_id FROM active_epochs WHERE namespace = ?",
            (namespace,),
        ).fetchone()
        active_epoch: str | None = None if row is None else str(row["epoch_id"])

        if active_epoch is None:
            orphaned_chain_row = connection.execute(
                """
                SELECT 1 FROM ledger_events WHERE namespace = ?
                UNION
                SELECT 1 FROM ledger_heads WHERE namespace = ?
                LIMIT 1
                """,
                (namespace, namespace),
            ).fetchone()
            if orphaned_chain_row is not None:
                raise LedgerIntegrityError(
                    IntegrityReason.SCOPE_MISMATCH,
                    IntegrityLocation(namespace=namespace, epoch_id=self._epoch_id),
                    "namespace chain exists without an active epoch pointer",
                )
            if establish:
                connection.execute(
                    "INSERT INTO active_epochs (namespace, epoch_id) VALUES (?, ?)",
                    (namespace, self._epoch_id),
                )
                return True
            return False

        if active_epoch != self._epoch_id:
            raise EpochConflictError(namespace, active_epoch, self._epoch_id)
        return True

    def _append_head(
        self,
        connection: sqlite3.Connection,
        namespace: str,
    ) -> tuple[StoredEvent | _TrustedHead | None, int]:
        """Use a same-process verified head unless another connection committed."""

        data_version = int(connection.execute("PRAGMA data_version").fetchone()[0])
        trusted = self._trusted_heads.get(namespace)
        if trusted is not None and trusted.data_version == data_version:
            self._require_active_epoch(connection, namespace, establish=False)
            row = connection.execute(
                """
                SELECT position, event_hash
                FROM ledger_heads
                WHERE namespace = ? AND epoch_id = ?
                """,
                (namespace, self._epoch_id),
            ).fetchone()
            if (
                row is not None
                and int(row["position"]) == trusted.position
                and str(row["event_hash"]) == trusted.event_hash
            ):
                return trusted, data_version

        verified_events = self._verified_events(connection, namespace)
        return (verified_events[-1] if verified_events else None), data_version

    def _stored_event_from_row(self, row: sqlite3.Row, namespace: str) -> StoredEvent:
        """Verify one unchanged-row lookup beneath an already trusted chain head."""

        location = IntegrityLocation(
            namespace=namespace,
            epoch_id=self._epoch_id,
            position=int(row["position"]),
            event_id=str(row["event_id"]),
        )
        event = self._event_from_canonical(bytes(row["canonical_bytes"]), location)
        if event.id != row["event_id"]:
            raise LedgerIntegrityError(
                IntegrityReason.EVENT_ID_MISMATCH,
                location,
                "indexed event ID differs from canonical event bytes",
            )
        if (
            event.namespace != namespace
            or row["namespace"] != namespace
            or row["epoch_id"] != self._epoch_id
        ):
            raise LedgerIntegrityError(
                IntegrityReason.SCOPE_MISMATCH,
                location,
                "stored event does not match the requested chain scope",
            )
        previous_hash = str(row["previous_hash"])
        expected_hash = compute_event_hash(event, previous_hash)
        if row["event_hash"] != expected_hash:
            raise LedgerIntegrityError(
                IntegrityReason.HASH_MISMATCH,
                location,
                "stored event hash differs from the recomputed hash",
            )
        return StoredEvent(
            **_event_fields(event),
            epoch_id=self._epoch_id,
            position=int(row["position"]),
            previous_hash=previous_hash,
            event_hash=expected_hash,
        )

    def _verified_events(
        self,
        connection: sqlite3.Connection,
        namespace: str,
    ) -> tuple[StoredEvent, ...]:
        has_active_epoch = self._require_active_epoch(connection, namespace, establish=False)
        resolved_epoch = self._epoch_id
        rows = connection.execute(
            f"""
            {_EVENT_SELECT}
            WHERE namespace = ? AND epoch_id = ?
            ORDER BY position ASC
            """,
            (namespace, resolved_epoch),
        ).fetchall()
        head = connection.execute(
            """
            SELECT position, event_hash
            FROM ledger_heads
            WHERE namespace = ? AND epoch_id = ?
            """,
            (namespace, resolved_epoch),
        ).fetchone()

        previous_hash = GENESIS_HASH
        verified: list[StoredEvent] = []
        for expected_position, row in enumerate(rows, start=1):
            location = IntegrityLocation(
                namespace=namespace,
                epoch_id=resolved_epoch,
                position=int(row["position"]),
                event_id=str(row["event_id"]),
            )
            if row["namespace"] != namespace or row["epoch_id"] != resolved_epoch:
                raise LedgerIntegrityError(
                    IntegrityReason.SCOPE_MISMATCH,
                    location,
                    "stored row does not match the requested chain scope",
                )
            if int(row["position"]) != expected_position:
                raise LedgerIntegrityError(
                    IntegrityReason.POSITION_GAP,
                    location,
                    f"expected position {expected_position}",
                )
            if row["previous_hash"] != previous_hash:
                raise LedgerIntegrityError(
                    IntegrityReason.PREDECESSOR_MISMATCH,
                    location,
                    "stored predecessor does not match the verified prior event",
                )
            event = self._event_from_canonical(bytes(row["canonical_bytes"]), location)
            if event.id != row["event_id"]:
                raise LedgerIntegrityError(
                    IntegrityReason.EVENT_ID_MISMATCH,
                    location,
                    "indexed event ID differs from canonical event bytes",
                )
            if event.namespace != namespace:
                raise LedgerIntegrityError(
                    IntegrityReason.SCOPE_MISMATCH,
                    location,
                    "canonical event namespace differs from its ledger scope",
                )
            expected_hash = compute_event_hash(event, previous_hash)
            if row["event_hash"] != expected_hash:
                raise LedgerIntegrityError(
                    IntegrityReason.HASH_MISMATCH,
                    location,
                    "stored event hash differs from the recomputed hash",
                )
            stored = StoredEvent(
                **_event_fields(event),
                epoch_id=resolved_epoch,
                position=expected_position,
                previous_hash=previous_hash,
                event_hash=expected_hash,
            )
            verified.append(stored)
            previous_hash = expected_hash

        if not verified and head is not None:
            raise LedgerIntegrityError(
                IntegrityReason.HEAD_MISMATCH,
                IntegrityLocation(namespace=namespace, epoch_id=resolved_epoch),
                "chain head exists without event rows",
            )
        if not verified and has_active_epoch:
            raise LedgerIntegrityError(
                IntegrityReason.HEAD_MISMATCH,
                IntegrityLocation(namespace=namespace, epoch_id=resolved_epoch),
                "active epoch pointer exists without chain rows",
            )
        if verified and (
            head is None
            or int(head["position"]) != len(verified)
            or head["event_hash"] != previous_hash
        ):
            raise LedgerIntegrityError(
                IntegrityReason.HEAD_MISMATCH,
                IntegrityLocation(
                    namespace=namespace,
                    epoch_id=resolved_epoch,
                    position=len(verified),
                    event_id=verified[-1].id,
                ),
                "persisted chain head does not match the verified final event",
            )
        return tuple(verified)

    @staticmethod
    def _event_from_canonical(
        canonical_bytes: bytes,
        location: IntegrityLocation,
    ) -> EventEnvelope:
        if len(canonical_bytes) > MAX_CANONICAL_EVENT_BYTES:
            raise LedgerIntegrityError(
                IntegrityReason.CANONICAL_BYTES_MISMATCH,
                location,
                "canonical event exceeds the supported byte limit",
            )
        if not canonical_bytes.startswith(DOMAIN_SEPARATOR):
            raise LedgerIntegrityError(
                IntegrityReason.CANONICAL_BYTES_MISMATCH,
                location,
                "canonical event is missing the version-1 domain separator",
            )
        try:
            raw_payload = canonical_bytes[len(DOMAIN_SEPARATOR) :].decode("utf-8")
            payload: Any = json.loads(raw_payload)
            if not isinstance(payload, dict):
                raise TypeError("canonical payload is not an object")
            event = EventEnvelope(
                schema_version=payload["schema_version"],
                id=payload["id"],
                namespace=payload["namespace"],
                event_type=payload["event_type"],
                actor_id=payload["actor_id"],
                content=payload["content"],
                source_type=SourceType(payload["source_type"]),
                event_time=_parse_timestamp(payload["event_time"]),
                transaction_time=_parse_timestamp(payload["transaction_time"]),
                metadata=payload["metadata"],
            )
            roundtrip_bytes = canonical_serialize(event)
        except (
            KeyError,
            TypeError,
            ValueError,
            UnicodeError,
            json.JSONDecodeError,
            RecursionError,
        ):
            raise LedgerIntegrityError(
                IntegrityReason.CANONICAL_BYTES_MISMATCH,
                location,
                "canonical event bytes cannot be decoded into a valid envelope",
            ) from None
        if roundtrip_bytes != canonical_bytes:
            raise LedgerIntegrityError(
                IntegrityReason.CANONICAL_BYTES_MISMATCH,
                location,
                "persisted event bytes are not in canonical form",
            )
        return event


def _event_fields(event: EventEnvelope) -> dict[str, Any]:
    return {
        "schema_version": event.schema_version,
        "id": event.id,
        "namespace": event.namespace,
        "event_type": event.event_type,
        "actor_id": event.actor_id,
        "content": _mutable_json_value(event.content),
        "source_type": event.source_type,
        "event_time": event.event_time,
        "transaction_time": event.transaction_time,
        "metadata": _mutable_json_value(event.metadata),
    }


def _mutable_json_value(value: Any) -> Any:
    if isinstance(value, dict) or hasattr(value, "items"):
        return {key: _mutable_json_value(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_mutable_json_value(item) for item in value]
    return value


def _parse_timestamp(value: object) -> datetime:
    if not isinstance(value, str):
        raise TypeError("timestamp must be a string")
    if not value.endswith("Z"):
        raise ValueError("timestamp must use UTC Z notation")
    return datetime.fromisoformat(f"{value[:-1]}+00:00")


def _first_value(row: sqlite3.Row | dict[str, object] | None) -> Any:
    if row is None:
        raise sqlite3.DatabaseError("expected one SQLite scalar row")
    if isinstance(row, dict):
        return next(iter(row.values()))
    return row[0]


def _is_transient_lock(error: sqlite3.OperationalError) -> bool:
    error_code = getattr(error, "sqlite_errorcode", None)
    if not isinstance(error_code, int):
        return False
    primary_code = error_code & 0xFF
    return primary_code in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}


def _required_identifier(value: object, *, field: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a string")
    if len(value) > MAX_IDENTIFIER_LENGTH * _MAX_CANONICAL_DECOMPOSITION_CODEPOINTS:
        raise ValueError(f"{field} exceeds the maximum length")
    normalized = unicodedata.normalize("NFC", value)
    try:
        normalized.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(f"{field} contains invalid Unicode") from None
    if not normalized.strip():
        raise ValueError(f"{field} must not be empty")
    if len(normalized) > MAX_IDENTIFIER_LENGTH:
        raise ValueError(f"{field} exceeds the maximum length")
    return normalized
