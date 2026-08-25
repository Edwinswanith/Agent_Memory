"""Rebuildable latest-state and FTS5 projection for memory events."""

from __future__ import annotations

import hashlib
import math
import re
import sqlite3
from collections.abc import Iterable, Mapping
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from threading import RLock
from typing import Literal

from agent_context_engine.codec import GENESIS_HASH
from agent_context_engine.domain import SourceType, StoredEvent
from agent_context_engine.errors import MemoryNotFoundError, ProjectionError
from agent_context_engine.memory.model import MemoryRecord, MemorySearchResult, MemoryTrust

_MEMORY_EVENT_TYPES = frozenset({"memory.observed", "memory.corrected", "memory.forgotten"})
_TOKEN_PATTERN = re.compile(r"[^\W_]+", re.UNICODE)
_MAX_CANDIDATES_PER_TERM = 4_096
_MIN_EXACT_TERM_CANDIDATES = 64


class SQLiteMemoryProjection:
    """A disposable namespace-scoped view derived from verified ledger events."""

    def __init__(self, path: str | Path) -> None:
        self._path = str(path)
        self._lock = RLock()
        self._closed = True
        connection: sqlite3.Connection | None = None
        try:
            connection = sqlite3.connect(
                self._path,
                isolation_level=None,
                check_same_thread=False,
                timeout=30.0,
            )
            connection.row_factory = sqlite3.Row
            self._connection = connection
            self._closed = False
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = FULL")
            connection.execute("PRAGMA busy_timeout = 30000")
            self._create_schema()
        except BaseException as error:
            if connection is not None:
                with suppress(sqlite3.DatabaseError):
                    connection.close()
            self._closed = True
            if isinstance(error, (sqlite3.DatabaseError, ValueError)):
                raise ProjectionError() from None
            raise

    def apply(self, event: StoredEvent) -> MemoryRecord | None:
        """Apply exactly the next event, or return the existing result for a retry."""

        if not isinstance(event, StoredEvent):
            raise TypeError("event must be a StoredEvent")
        with self._transaction() as connection:
            return self._apply(connection, event)

    def rebuild(self, namespace: str, events: Iterable[StoredEvent]) -> None:
        """Replace one namespace projection using verified append order."""

        with self._transaction() as connection:
            row_ids = connection.execute(
                "SELECT projection_id FROM memory_records WHERE namespace = ?",
                (namespace,),
            ).fetchall()
            for row in row_ids:
                connection.execute(
                    "DELETE FROM memory_fts WHERE rowid = ?",
                    (int(row["projection_id"]),),
                )
            connection.execute("DELETE FROM memory_records WHERE namespace = ?", (namespace,))
            connection.execute(
                "DELETE FROM memory_projection_state WHERE namespace = ?",
                (namespace,),
            )
            for event in events:
                if event.namespace != namespace:
                    raise ProjectionError()
                self._apply(connection, event)

    def current(self, namespace: str, memory_id: str) -> MemoryRecord | None:
        """Return one active current record in the exact namespace."""

        with self._lock:
            self._require_open()
            row = self._connection.execute(
                """
                SELECT * FROM memory_records
                WHERE namespace = ? AND memory_id = ? AND active = 1
                """,
                (namespace, memory_id),
            ).fetchone()
        return None if row is None else _record_from_row(row)

    def search(
        self,
        namespace: str,
        query: str,
        *,
        top_k: int,
    ) -> tuple[MemorySearchResult, ...]:
        """Run quoted lexical retrieval after an exact namespace filter."""

        tokens = _query_tokens(query)
        if not tokens:
            return ()
        with self._lock:
            self._require_open()
            total_documents = int(
                self._connection.execute(
                    """
                    SELECT COUNT(*) AS document_count FROM memory_records
                    WHERE namespace = ? AND active = 1
                    """,
                    (namespace,),
                ).fetchone()["document_count"]
            )
            candidate_ids = {
                int(row["rowid"])
                for row in self._connection.execute(
                    """
                    SELECT rowid FROM memory_fts
                    WHERE memory_fts MATCH ?
                    LIMIT ?
                    """,
                    (_candidate_query(namespace, tokens), _MAX_CANDIDATES_PER_TERM),
                ).fetchall()
            }
            exact_term_limit = max(_MIN_EXACT_TERM_CANDIDATES, top_k * 8)
            for token in tokens:
                candidate_ids.update(
                    int(row["rowid"])
                    for row in self._connection.execute(
                        """
                        SELECT rowid FROM memory_fts
                        WHERE memory_fts MATCH ?
                        LIMIT ?
                        """,
                        (_term_query(namespace, token), exact_term_limit),
                    ).fetchall()
                )
            ordered_candidate_ids = sorted(candidate_ids)
            self._connection.execute("DELETE FROM memory_candidate_ids")
            self._connection.executemany(
                "INSERT INTO memory_candidate_ids(projection_id) VALUES (?)",
                ((candidate_id,) for candidate_id in ordered_candidate_ids),
            )
            rows = self._connection.execute(
                """
                SELECT records.* FROM memory_candidate_ids AS candidates
                JOIN memory_records AS records
                  ON records.projection_id = candidates.projection_id
                WHERE records.namespace = ? AND records.active = 1
                """,
                (namespace,),
            ).fetchall()
            rows_by_id = {int(row["projection_id"]): row for row in rows}

        if not rows_by_id:
            return ()
        tokenized_documents = {
            projection_id: _query_tokens(str(row["text"]))
            for projection_id, row in rows_by_id.items()
        }
        term_documents = {
            token: {
                projection_id
                for projection_id, document_tokens in tokenized_documents.items()
                if token in document_tokens
            }
            for token in tokens
        }
        average_length = sum(map(len, tokenized_documents.values())) / len(tokenized_documents)
        ranked = sorted(
            (
                (
                    _bm25_score(
                        document_tokens=tokenized_documents[projection_id],
                        query_tokens=tokens,
                        term_documents=term_documents,
                        total_documents=total_documents,
                        average_length=average_length,
                    ),
                    row,
                )
                for projection_id, row in rows_by_id.items()
            ),
            key=lambda item: (item[0], int(item[1]["ledger_position"])),
            reverse=True,
        )
        return tuple(
            MemorySearchResult(memory=_record_from_row(row), score=score)
            for score, row in ranked[:top_k]
        )

    def close(self) -> None:
        """Close the projection connection."""

        with self._lock:
            if not self._closed:
                self._connection.close()
                self._closed = True

    def _create_schema(self) -> None:
        self._connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS memory_records (
                projection_id INTEGER PRIMARY KEY,
                namespace TEXT NOT NULL,
                memory_id TEXT NOT NULL,
                text TEXT NOT NULL,
                active INTEGER NOT NULL CHECK (active IN (0, 1)),
                trust TEXT NOT NULL,
                source_event_id TEXT NOT NULL,
                source_event_hash TEXT NOT NULL,
                epoch_id TEXT NOT NULL,
                ledger_position INTEGER NOT NULL CHECK (ledger_position > 0),
                actor_id TEXT NOT NULL,
                source_type TEXT NOT NULL,
                event_time TEXT NOT NULL,
                transaction_time TEXT NOT NULL,
                UNIQUE (namespace, memory_id)
            ) STRICT;

            CREATE TABLE IF NOT EXISTS memory_projection_state (
                namespace TEXT PRIMARY KEY,
                epoch_id TEXT NOT NULL,
                last_position INTEGER NOT NULL CHECK (last_position > 0),
                last_event_hash TEXT NOT NULL
            ) STRICT;

            CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(
                scope_token,
                namespace UNINDEXED,
                memory_id UNINDEXED,
                text,
                tokenize = 'unicode61 remove_diacritics 2'
            );

            CREATE TEMP TABLE IF NOT EXISTS memory_candidate_ids (
                projection_id INTEGER PRIMARY KEY
            ) STRICT;
            """
        )

    def _apply(
        self,
        connection: sqlite3.Connection,
        event: StoredEvent,
    ) -> MemoryRecord | None:
        state = connection.execute(
            "SELECT * FROM memory_projection_state WHERE namespace = ?",
            (event.namespace,),
        ).fetchone()
        if state is None:
            if event.position != 1 or event.previous_hash != GENESIS_HASH:
                raise ProjectionError()
        else:
            if str(state["epoch_id"]) != event.epoch_id:
                raise ProjectionError()
            last_position = int(state["last_position"])
            if event.position <= last_position:
                memory_id = _memory_id(event)
                if memory_id is None:
                    return None
                existing = connection.execute(
                    """
                    SELECT * FROM memory_records
                    WHERE namespace = ? AND memory_id = ?
                    """,
                    (event.namespace, memory_id),
                ).fetchone()
                if existing is None:
                    return None
                return _record_from_row(existing)
            if event.position != last_position + 1 or event.previous_hash != str(
                state["last_event_hash"]
            ):
                raise ProjectionError()

        record: MemoryRecord | None = None
        if event.event_type in _MEMORY_EVENT_TYPES:
            record = self._apply_memory_event(connection, event)

        connection.execute(
            """
            INSERT INTO memory_projection_state (
                namespace, epoch_id, last_position, last_event_hash
            ) VALUES (?, ?, ?, ?)
            ON CONFLICT(namespace) DO UPDATE SET
                epoch_id = excluded.epoch_id,
                last_position = excluded.last_position,
                last_event_hash = excluded.last_event_hash
            """,
            (event.namespace, event.epoch_id, event.position, event.event_hash),
        )
        return record

    def _apply_memory_event(
        self,
        connection: sqlite3.Connection,
        event: StoredEvent,
    ) -> MemoryRecord:
        memory_id, text = _memory_payload(event)
        existing = connection.execute(
            "SELECT * FROM memory_records WHERE namespace = ? AND memory_id = ?",
            (event.namespace, memory_id),
        ).fetchone()

        if event.event_type == "memory.observed":
            if existing is not None:
                raise ProjectionError()
            cursor = connection.execute(
                """
                INSERT INTO memory_records (
                    namespace, memory_id, text, active, trust, source_event_id,
                    source_event_hash, epoch_id, ledger_position, actor_id,
                    source_type, event_time, transaction_time
                ) VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                _record_values(event, memory_id, text),
            )
            if cursor.lastrowid is None:  # pragma: no cover - SQLite insert contract
                raise ProjectionError()
            projection_id = cursor.lastrowid
        else:
            if existing is None or not bool(existing["active"]):
                raise MemoryNotFoundError()
            projection_id = int(existing["projection_id"])
            connection.execute("DELETE FROM memory_fts WHERE rowid = ?", (projection_id,))
            active = 0 if event.event_type == "memory.forgotten" else 1
            if event.event_type == "memory.forgotten":
                text = str(existing["text"])
            connection.execute(
                """
                UPDATE memory_records SET
                    text = ?, active = ?, trust = ?, source_event_id = ?,
                    source_event_hash = ?, epoch_id = ?, ledger_position = ?,
                    actor_id = ?, source_type = ?, event_time = ?, transaction_time = ?
                WHERE projection_id = ?
                """,
                (
                    text,
                    active,
                    *_provenance_values(event),
                    projection_id,
                ),
            )

        if event.event_type != "memory.forgotten":
            connection.execute(
                """
                INSERT INTO memory_fts(rowid, scope_token, namespace, memory_id, text)
                VALUES (?, ?, ?, ?, ?)
                """,
                (projection_id, _scope_token(event.namespace), event.namespace, memory_id, text),
            )
        row = connection.execute(
            "SELECT * FROM memory_records WHERE projection_id = ?",
            (projection_id,),
        ).fetchone()
        if row is None:  # pragma: no cover - guarded by the transaction above
            raise ProjectionError()
        return _record_from_row(row)

    def _transaction(self) -> _ProjectionTransaction:
        return _ProjectionTransaction(self)

    def _require_open(self) -> None:
        if self._closed:
            raise ProjectionError()


class _ProjectionTransaction:
    """Small transaction context that redacts SQLite backend diagnostics."""

    def __init__(self, projection: SQLiteMemoryProjection) -> None:
        self._projection = projection

    def __enter__(self) -> sqlite3.Connection:
        self._projection._lock.acquire()
        try:
            self._projection._require_open()
            self._projection._connection.execute("BEGIN IMMEDIATE")
            return self._projection._connection
        except BaseException:
            self._projection._lock.release()
            raise

    def __exit__(
        self,
        error_type: object,
        error: object,
        traceback: object,
    ) -> Literal[False]:
        try:
            if error_type is None:
                self._projection._connection.commit()
            else:
                self._projection._connection.rollback()
        except sqlite3.DatabaseError:
            raise ProjectionError() from None
        finally:
            self._projection._lock.release()
        if error_type is not None and isinstance(error, sqlite3.DatabaseError):
            raise ProjectionError() from None
        return False


def _memory_id(event: StoredEvent) -> str | None:
    if event.event_type not in _MEMORY_EVENT_TYPES or not isinstance(event.content, Mapping):
        return None
    value = event.content.get("memory_id")
    return value if isinstance(value, str) else None


def _memory_payload(event: StoredEvent) -> tuple[str, str]:
    if not isinstance(event.content, Mapping):
        raise ProjectionError()
    memory_id = event.content.get("memory_id")
    text = event.content.get("text", "")
    if not isinstance(memory_id, str) or not isinstance(text, str):
        raise ProjectionError()
    return memory_id, text


def _trust(event: StoredEvent) -> MemoryTrust:
    value = event.metadata.get("trust")
    if not isinstance(value, str):
        raise ProjectionError()
    try:
        return MemoryTrust(value)
    except (TypeError, ValueError):
        raise ProjectionError() from None


def _timestamp(value: datetime) -> str:
    return value.isoformat(timespec="microseconds")


def _provenance_values(event: StoredEvent) -> tuple[object, ...]:
    return (
        _trust(event).value,
        event.id,
        event.event_hash,
        event.epoch_id,
        event.position,
        event.actor_id,
        event.source_type.value,
        _timestamp(event.event_time),
        _timestamp(event.transaction_time),
    )


def _record_values(event: StoredEvent, memory_id: str, text: str) -> tuple[object, ...]:
    return (event.namespace, memory_id, text, *_provenance_values(event))


def _record_from_row(row: sqlite3.Row) -> MemoryRecord:
    return MemoryRecord(
        namespace=str(row["namespace"]),
        memory_id=str(row["memory_id"]),
        text=str(row["text"]),
        active=bool(row["active"]),
        source_event_id=str(row["source_event_id"]),
        source_event_hash=str(row["source_event_hash"]),
        epoch_id=str(row["epoch_id"]),
        ledger_position=int(row["ledger_position"]),
        actor_id=str(row["actor_id"]),
        source_type=SourceType(str(row["source_type"])),
        trust=MemoryTrust(str(row["trust"])),
        event_time=datetime.fromisoformat(str(row["event_time"])),
        transaction_time=datetime.fromisoformat(str(row["transaction_time"])),
    )


def _query_tokens(query: str) -> tuple[str, ...]:
    if not isinstance(query, str):
        raise TypeError("query must be a string")
    tokens: list[str] = []
    for token in _TOKEN_PATTERN.findall(query.casefold()):
        if token in tokens:
            continue
        tokens.append(token)
        if len(tokens) == 32:
            break
    return tuple(tokens)


def _candidate_query(namespace: str, tokens: tuple[str, ...]) -> str:
    text_query = " OR ".join(f'text : "{token}"' for token in tokens)
    return f'scope_token : "{_scope_token(namespace)}" AND ({text_query})'


def _term_query(namespace: str, token: str) -> str:
    return f'scope_token : "{_scope_token(namespace)}" AND text : "{token}"'


def _scope_token(namespace: str) -> str:
    return hashlib.sha256(namespace.encode("utf-8")).hexdigest()


def _bm25_score(
    *,
    document_tokens: tuple[str, ...],
    query_tokens: tuple[str, ...],
    term_documents: dict[str, set[int]],
    total_documents: int,
    average_length: float,
) -> float:
    k1 = 1.2
    length_weight = 0.75
    length_ratio = len(document_tokens) / (average_length or 1.0)
    score = 0.0
    for token in query_tokens:
        frequency = document_tokens.count(token)
        if not frequency:
            continue
        document_frequency = len(term_documents[token])
        inverse_document_frequency = math.log(
            1.0 + (total_documents - document_frequency + 0.5) / (document_frequency + 0.5)
        )
        denominator = frequency + k1 * (1.0 - length_weight + length_weight * length_ratio)
        score += inverse_document_frequency * frequency * (k1 + 1.0) / denominator
    return score
