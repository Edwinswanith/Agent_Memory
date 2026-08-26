"""Rebuildable latest-state and FTS5 projection for memory events."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import struct
from collections.abc import Iterable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Literal, TypedDict

from agent_context_engine.codec import GENESIS_HASH
from agent_context_engine.domain import SourceType, StoredEvent
from agent_context_engine.errors import MemoryNotFoundError, ProjectionError
from agent_context_engine.memory.model import (
    ClaimRecord,
    ClaimStatus,
    MemoryRecord,
    MemorySearchResult,
    MemoryTrust,
)
from agent_context_engine.memory.retrieval import retrieval_weights

_MEMORY_EVENT_TYPES = frozenset({"memory.observed", "memory.corrected", "memory.forgotten"})
_CLAIM_EVENT_TYPES = frozenset({"claim.observed", "claim.corrected", "claim.retracted"})
_TOKEN_PATTERN = re.compile(r"[^\W_]+", re.UNICODE)
_RRF_RANK_CONSTANT = 60

SemanticVector = tuple[str, tuple[float, ...]]


class _ClaimPayload(TypedDict):
    claim_id: str
    subject_id: str
    predicate: str
    value: object
    value_type: str
    valid_from: datetime
    valid_to: datetime | None
    authority: str
    status: ClaimStatus
    supersedes: str | None


@dataclass(frozen=True, slots=True)
class ProjectionCheckpoint:
    """Last canonical event consumed by one namespace projection."""

    epoch_id: str
    position: int
    event_hash: str


@dataclass(frozen=True, slots=True)
class QuarantinedProjectionEvent:
    """Canonical event skipped by the disposable current-memory view."""

    namespace: str
    ledger_position: int
    source_event_id: str
    source_event_hash: str
    reason: str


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

    def apply(
        self,
        event: StoredEvent,
        *,
        semantic_vector: SemanticVector | None = None,
    ) -> MemoryRecord | None:
        """Apply exactly the next event, or return the existing result for a retry."""

        if not isinstance(event, StoredEvent):
            raise TypeError("event must be a StoredEvent")
        with self._transaction() as connection:
            return self._apply(connection, event, semantic_vector=semantic_vector)

    def apply_many(
        self,
        events: Iterable[StoredEvent],
        *,
        semantic_vectors: Mapping[str, SemanticVector] | None = None,
    ) -> tuple[MemoryRecord, ...]:
        """Apply an ordered verified suffix atomically."""

        prepared = tuple(events)
        vectors = {} if semantic_vectors is None else semantic_vectors
        records: list[MemoryRecord] = []
        with self._transaction() as connection:
            for event in prepared:
                record = self._apply(
                    connection,
                    event,
                    semantic_vector=vectors.get(event.event_hash),
                )
                if record is not None:
                    records.append(record)
        return tuple(records)

    def rebuild(
        self,
        namespace: str,
        events: Iterable[StoredEvent],
        *,
        semantic_vectors: Mapping[str, SemanticVector] | None = None,
    ) -> None:
        """Replace one namespace projection using verified append order."""

        vectors = {} if semantic_vectors is None else semantic_vectors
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
            connection.execute("DELETE FROM memory_embeddings WHERE namespace = ?", (namespace,))
            connection.execute("DELETE FROM claim_versions WHERE namespace = ?", (namespace,))
            connection.execute(
                "DELETE FROM rolling_claim_summary WHERE namespace = ?", (namespace,)
            )
            connection.execute(
                "DELETE FROM memory_projection_quarantine WHERE namespace = ?",
                (namespace,),
            )
            connection.execute(
                "DELETE FROM memory_projection_state WHERE namespace = ?",
                (namespace,),
            )
            for event in events:
                if event.namespace != namespace:
                    raise ProjectionError()
                self._apply(
                    connection,
                    event,
                    semantic_vector=vectors.get(event.event_hash),
                )

    def checkpoint(self, namespace: str) -> ProjectionCheckpoint | None:
        """Return the persisted catch-up checkpoint for one namespace."""

        with self._lock:
            self._require_open()
            row = self._connection.execute(
                "SELECT * FROM memory_projection_state WHERE namespace = ?",
                (namespace,),
            ).fetchone()
        if row is None:
            return None
        return ProjectionCheckpoint(
            epoch_id=str(row["epoch_id"]),
            position=int(row["last_position"]),
            event_hash=str(row["last_event_hash"]),
        )

    def quarantined(self, namespace: str) -> tuple[QuarantinedProjectionEvent, ...]:
        """Return projection-only quarantine diagnostics without canonical payload text."""

        with self._lock:
            self._require_open()
            rows = self._connection.execute(
                """
                SELECT * FROM memory_projection_quarantine
                WHERE namespace = ? ORDER BY ledger_position
                """,
                (namespace,),
            ).fetchall()
        return tuple(
            QuarantinedProjectionEvent(
                namespace=str(row["namespace"]),
                ledger_position=int(row["ledger_position"]),
                source_event_id=str(row["source_event_id"]),
                source_event_hash=str(row["source_event_hash"]),
                reason=str(row["reason"]),
            )
            for row in rows
        )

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

    def claim_by_id(self, namespace: str, claim_id: str) -> ClaimRecord | None:
        """Return one claim version by ID inside the exact namespace."""

        with self._lock:
            self._require_open()
            row = self._connection.execute(
                "SELECT * FROM claim_versions WHERE namespace = ? AND claim_id = ?",
                (namespace, claim_id),
            ).fetchone()
        return None if row is None else _claim_from_row(row)

    def claim_at(
        self,
        namespace: str,
        subject_id: str,
        predicate: str,
        *,
        valid_at: datetime,
        known_at: datetime | None,
    ) -> ClaimRecord | None:
        """Select a claim by valid time and optional knowledge time."""

        with self._lock:
            self._require_open()
            if known_at is None:
                row = self._connection.execute(
                    """
                    SELECT * FROM claim_versions
                    WHERE namespace = ? AND subject_id = ? AND predicate = ?
                      AND valid_from <= ? AND (valid_to IS NULL OR valid_to > ?)
                    ORDER BY transaction_from DESC, ledger_position DESC
                    LIMIT 1
                    """,
                    (
                        namespace,
                        subject_id,
                        predicate,
                        _timestamp(valid_at),
                        _timestamp(valid_at),
                    ),
                ).fetchone()
            else:
                row = self._connection.execute(
                    """
                    SELECT * FROM claim_versions
                    WHERE namespace = ? AND subject_id = ? AND predicate = ?
                      AND valid_from <= ? AND (valid_to IS NULL OR valid_to > ?)
                      AND transaction_from <= ?
                      AND (transaction_to IS NULL OR transaction_to > ?)
                    ORDER BY transaction_from DESC, ledger_position DESC
                    LIMIT 1
                    """,
                    (
                        namespace,
                        subject_id,
                        predicate,
                        _timestamp(valid_at),
                        _timestamp(valid_at),
                        _timestamp(known_at),
                        _timestamp(known_at),
                    ),
                ).fetchone()
        if row is None:
            return None
        claim = _claim_from_row(row)
        return None if claim.status is ClaimStatus.RETRACTED else claim

    def claim_lineage(self, namespace: str, claim_id: str) -> tuple[ClaimRecord, ...]:
        """Return the oldest-to-newest supersession chain for one claim."""

        lineage: list[ClaimRecord] = []
        seen: set[str] = set()
        next_id: str | None = claim_id
        with self._lock:
            self._require_open()
            while next_id is not None:
                if next_id in seen:
                    raise ProjectionError()
                seen.add(next_id)
                row = self._connection.execute(
                    "SELECT * FROM claim_versions WHERE namespace = ? AND claim_id = ?",
                    (namespace, next_id),
                ).fetchone()
                if row is None:
                    raise MemoryNotFoundError()
                claim = _claim_from_row(row)
                lineage.append(claim)
                next_id = claim.supersedes
        lineage.reverse()
        return tuple(lineage)

    def rolling_claims(
        self,
        namespace: str,
        *,
        subject_id: str | None,
        limit: int,
    ) -> tuple[ClaimRecord, ...]:
        """Return active latest-recorded claims in deterministic key order."""

        with self._lock:
            self._require_open()
            if subject_id is None:
                rows = self._connection.execute(
                    """
                    SELECT versions.*
                    FROM rolling_claim_summary AS summary
                    JOIN claim_versions AS versions
                      ON versions.namespace = summary.namespace
                     AND versions.claim_id = summary.claim_id
                    WHERE summary.namespace = ? AND summary.status = 'active'
                    ORDER BY summary.subject_id, summary.predicate
                    LIMIT ?
                    """,
                    (namespace, limit),
                ).fetchall()
            else:
                rows = self._connection.execute(
                    """
                    SELECT versions.*
                    FROM rolling_claim_summary AS summary
                    JOIN claim_versions AS versions
                      ON versions.namespace = summary.namespace
                     AND versions.claim_id = summary.claim_id
                    WHERE summary.namespace = ? AND summary.subject_id = ?
                      AND summary.status = 'active'
                    ORDER BY summary.subject_id, summary.predicate
                    LIMIT ?
                    """,
                    (namespace, subject_id, limit),
                ).fetchall()
        return tuple(_claim_from_row(row) for row in rows)

    def search(
        self,
        namespace: str,
        query: str,
        *,
        top_k: int,
        semantic_vector: SemanticVector | None = None,
    ) -> tuple[MemorySearchResult, ...]:
        """Run namespace-first lexical retrieval and optional RRF semantic fusion."""

        tokens = _query_tokens(query)
        if not tokens and semantic_vector is None:
            return ()
        with self._lock:
            self._require_open()
            lexical_rows: tuple[sqlite3.Row, ...] = ()
            if tokens:
                lexical_limit = max(top_k * 4, 20) if semantic_vector is not None else top_k
                lexical_rows = tuple(
                    self._connection.execute(
                        """
                        SELECT records.*, -hits.rank AS lexical_score
                        FROM (
                            SELECT rowid, rank FROM memory_fts
                            WHERE memory_fts MATCH ?
                            ORDER BY rank
                            LIMIT ?
                        ) AS hits
                        JOIN memory_records AS records
                          ON records.projection_id = hits.rowid
                        WHERE records.namespace = ? AND records.active = 1
                        ORDER BY hits.rank ASC, records.ledger_position DESC
                        """,
                        (_candidate_query(namespace, tokens), lexical_limit, namespace),
                    ).fetchall()
                )
            semantic_rows: tuple[sqlite3.Row, ...] = ()
            if semantic_vector is not None:
                model_id, _ = semantic_vector
                semantic_rows = tuple(
                    self._connection.execute(
                        """
                        SELECT records.*, embeddings.vector, embeddings.dimensions
                        FROM memory_embeddings AS embeddings
                        JOIN memory_records AS records
                          ON records.namespace = embeddings.namespace
                         AND records.memory_id = embeddings.memory_id
                        WHERE records.namespace = ? AND records.active = 1
                          AND embeddings.model_id = ?
                        """,
                        (namespace, model_id),
                    ).fetchall()
                )

        lexical_ranked = [(float(row["lexical_score"]), row) for row in lexical_rows]

        if semantic_vector is None:
            return tuple(
                MemorySearchResult(memory=_record_from_row(row), score=score)
                for score, row in lexical_ranked[:top_k]
            )

        _, query_vector = semantic_vector
        weights = retrieval_weights(query)
        semantic_ranked = sorted(
            (
                (_dot(query_vector, _decode_vector(row["vector"], int(row["dimensions"]))), row)
                for row in semantic_rows
            ),
            key=lambda item: (item[0], int(item[1]["ledger_position"])),
            reverse=True,
        )
        semantic_ranked = [item for item in semantic_ranked if item[0] > 0.0]
        fusion_depth = max(top_k * 4, 20)
        fused_scores: dict[str, float] = {}
        records: dict[str, MemoryRecord] = {}
        positions: dict[str, int] = {}
        weighted_rankings = (
            (weights.lexical, lexical_ranked[:fusion_depth]),
            (weights.semantic, semantic_ranked[:fusion_depth]),
        )
        for channel_weight, ranking in weighted_rankings:
            for rank, (_, row) in enumerate(ranking, start=1):
                memory_id = str(row["memory_id"])
                fused_scores[memory_id] = fused_scores.get(memory_id, 0.0) + channel_weight / (
                    _RRF_RANK_CONSTANT + rank
                )
                records[memory_id] = _record_from_row(row)
                positions[memory_id] = int(row["ledger_position"])
        ordered = sorted(
            fused_scores,
            key=lambda memory_id: (fused_scores[memory_id], positions[memory_id]),
            reverse=True,
        )
        return tuple(
            MemorySearchResult(
                memory=records[memory_id],
                score=fused_scores[memory_id],
                channel="hybrid",
                profile=weights.profile.value,
            )
            for memory_id in ordered[:top_k]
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

            CREATE TABLE IF NOT EXISTS memory_projection_quarantine (
                namespace TEXT NOT NULL,
                epoch_id TEXT NOT NULL,
                ledger_position INTEGER NOT NULL CHECK (ledger_position > 0),
                source_event_id TEXT NOT NULL,
                source_event_hash TEXT NOT NULL,
                reason TEXT NOT NULL,
                PRIMARY KEY (namespace, epoch_id, ledger_position)
            ) STRICT;

            CREATE TABLE IF NOT EXISTS memory_embeddings (
                namespace TEXT NOT NULL,
                memory_id TEXT NOT NULL,
                model_id TEXT NOT NULL,
                dimensions INTEGER NOT NULL CHECK (dimensions > 0),
                vector BLOB NOT NULL,
                source_event_hash TEXT NOT NULL,
                PRIMARY KEY (namespace, memory_id, model_id)
            ) STRICT;

            CREATE TABLE IF NOT EXISTS claim_versions (
                namespace TEXT NOT NULL,
                claim_id TEXT NOT NULL,
                subject_id TEXT NOT NULL,
                predicate TEXT NOT NULL,
                value_json TEXT NOT NULL,
                value_type TEXT NOT NULL,
                valid_from TEXT NOT NULL,
                valid_to TEXT,
                transaction_from TEXT NOT NULL,
                transaction_to TEXT,
                source_event_id TEXT NOT NULL,
                source_event_hash TEXT NOT NULL,
                epoch_id TEXT NOT NULL,
                ledger_position INTEGER NOT NULL CHECK (ledger_position > 0),
                actor_id TEXT NOT NULL,
                source_type TEXT NOT NULL,
                trust TEXT NOT NULL,
                authority TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('active', 'retracted')),
                supersedes TEXT,
                PRIMARY KEY (namespace, claim_id)
            ) STRICT;

            CREATE INDEX IF NOT EXISTS claim_versions_temporal_lookup
            ON claim_versions (
                namespace, subject_id, predicate, valid_from,
                transaction_from, transaction_to
            );

            CREATE TABLE IF NOT EXISTS rolling_claim_summary (
                namespace TEXT NOT NULL,
                subject_id TEXT NOT NULL,
                predicate TEXT NOT NULL,
                claim_id TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('active', 'retracted')),
                PRIMARY KEY (namespace, subject_id, predicate)
            ) STRICT;

            CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(
                scope_token,
                namespace UNINDEXED,
                memory_id UNINDEXED,
                text,
                tokenize = 'unicode61 remove_diacritics 2'
            );

            """
        )

    def _apply(
        self,
        connection: sqlite3.Connection,
        event: StoredEvent,
        *,
        semantic_vector: SemanticVector | None,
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
            try:
                record = self._apply_memory_event(
                    connection,
                    event,
                    semantic_vector=semantic_vector,
                )
            except (MemoryNotFoundError, ProjectionError) as error:
                connection.execute(
                    """
                    INSERT INTO memory_projection_quarantine (
                        namespace, epoch_id, ledger_position, source_event_id,
                        source_event_hash, reason
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(namespace, epoch_id, ledger_position) DO UPDATE SET
                        source_event_id = excluded.source_event_id,
                        source_event_hash = excluded.source_event_hash,
                        reason = excluded.reason
                    """,
                    (
                        event.namespace,
                        event.epoch_id,
                        event.position,
                        event.id,
                        event.event_hash,
                        error.code,
                    ),
                )
        elif event.event_type in _CLAIM_EVENT_TYPES:
            try:
                self._apply_claim_event(connection, event)
            except (MemoryNotFoundError, ProjectionError) as error:
                connection.execute(
                    """
                    INSERT INTO memory_projection_quarantine (
                        namespace, epoch_id, ledger_position, source_event_id,
                        source_event_hash, reason
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(namespace, epoch_id, ledger_position) DO UPDATE SET
                        source_event_id = excluded.source_event_id,
                        source_event_hash = excluded.source_event_hash,
                        reason = excluded.reason
                    """,
                    (
                        event.namespace,
                        event.epoch_id,
                        event.position,
                        event.id,
                        event.event_hash,
                        error.code,
                    ),
                )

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

    def _apply_claim_event(
        self,
        connection: sqlite3.Connection,
        event: StoredEvent,
    ) -> None:
        payload = _claim_payload(event)
        supersedes = payload["supersedes"]
        if event.event_type == "claim.observed":
            if supersedes is not None:
                raise ProjectionError()
        else:
            if not isinstance(supersedes, str):
                raise ProjectionError()
            prior = connection.execute(
                "SELECT * FROM claim_versions WHERE namespace = ? AND claim_id = ?",
                (event.namespace, supersedes),
            ).fetchone()
            if prior is None or prior["transaction_to"] is not None:
                raise MemoryNotFoundError()
            if (
                str(prior["subject_id"]) != payload["subject_id"]
                or str(prior["predicate"]) != payload["predicate"]
            ):
                raise ProjectionError()
            connection.execute(
                """
                UPDATE claim_versions SET transaction_to = ?
                WHERE namespace = ? AND claim_id = ?
                """,
                (_timestamp(event.transaction_time), event.namespace, supersedes),
            )

        try:
            connection.execute(
                """
                INSERT INTO claim_versions (
                    namespace, claim_id, subject_id, predicate, value_json, value_type,
                    valid_from, valid_to, transaction_from, transaction_to,
                    source_event_id, source_event_hash, epoch_id, ledger_position,
                    actor_id, source_type, trust, authority, status, supersedes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.namespace,
                    payload["claim_id"],
                    payload["subject_id"],
                    payload["predicate"],
                    json.dumps(
                        payload["value"], ensure_ascii=False, separators=(",", ":"), sort_keys=True
                    ),
                    payload["value_type"],
                    _timestamp(payload["valid_from"]),
                    None if payload["valid_to"] is None else _timestamp(payload["valid_to"]),
                    _timestamp(event.transaction_time),
                    event.id,
                    event.event_hash,
                    event.epoch_id,
                    event.position,
                    event.actor_id,
                    event.source_type.value,
                    _trust(event).value,
                    payload["authority"],
                    payload["status"].value,
                    supersedes,
                ),
            )
        except sqlite3.IntegrityError:
            raise ProjectionError() from None
        connection.execute(
            """
            INSERT INTO rolling_claim_summary (
                namespace, subject_id, predicate, claim_id, status
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(namespace, subject_id, predicate) DO UPDATE SET
                claim_id = excluded.claim_id,
                status = excluded.status
            """,
            (
                event.namespace,
                payload["subject_id"],
                payload["predicate"],
                payload["claim_id"],
                payload["status"].value,
            ),
        )

    def _apply_memory_event(
        self,
        connection: sqlite3.Connection,
        event: StoredEvent,
        *,
        semantic_vector: SemanticVector | None,
    ) -> MemoryRecord:
        memory_id, text = _memory_payload(event)
        existing = connection.execute(
            "SELECT * FROM memory_records WHERE namespace = ? AND memory_id = ?",
            (event.namespace, memory_id),
        ).fetchone()

        if event.event_type == "memory.observed":
            if existing is None:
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
                projection_id = int(existing["projection_id"])
                connection.execute("DELETE FROM memory_fts WHERE rowid = ?", (projection_id,))
                connection.execute(
                    """
                    UPDATE memory_records SET
                        text = ?, active = 1, trust = ?, source_event_id = ?,
                        source_event_hash = ?, epoch_id = ?, ledger_position = ?,
                        actor_id = ?, source_type = ?, event_time = ?, transaction_time = ?
                    WHERE projection_id = ?
                    """,
                    (text, *_provenance_values(event), projection_id),
                )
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

        connection.execute(
            "DELETE FROM memory_embeddings WHERE namespace = ? AND memory_id = ?",
            (event.namespace, memory_id),
        )

        if event.event_type != "memory.forgotten":
            connection.execute(
                """
                INSERT INTO memory_fts(rowid, scope_token, namespace, memory_id, text)
                VALUES (?, ?, ?, ?, ?)
                """,
                (projection_id, _scope_token(event.namespace), event.namespace, memory_id, text),
            )
            if semantic_vector is not None:
                model_id, vector = semantic_vector
                connection.execute(
                    """
                    INSERT INTO memory_embeddings (
                        namespace, memory_id, model_id, dimensions, vector, source_event_hash
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event.namespace,
                        memory_id,
                        model_id,
                        len(vector),
                        _encode_vector(vector),
                        event.event_hash,
                    ),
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


def _claim_payload(event: StoredEvent) -> _ClaimPayload:
    if not isinstance(event.content, Mapping):
        raise ProjectionError()
    required_strings = ("claim_id", "subject_id", "predicate", "value_type", "authority")
    string_values: dict[str, str] = {}
    for field in required_strings:
        value = event.content.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ProjectionError()
        string_values[field] = value
    valid_from = _claim_datetime(event.content.get("valid_from"))
    raw_valid_to = event.content.get("valid_to")
    valid_to = None if raw_valid_to is None else _claim_datetime(raw_valid_to)
    if valid_to is not None and valid_to <= valid_from:
        raise ProjectionError()
    supersedes = event.content.get("supersedes")
    if supersedes is not None and (not isinstance(supersedes, str) or not supersedes.strip()):
        raise ProjectionError()
    expected_status = (
        ClaimStatus.RETRACTED if event.event_type == "claim.retracted" else ClaimStatus.ACTIVE
    )
    if event.content.get("status") != expected_status.value:
        raise ProjectionError()
    return _ClaimPayload(
        claim_id=string_values["claim_id"],
        subject_id=string_values["subject_id"],
        predicate=string_values["predicate"],
        value=event.content.get("value"),
        value_type=string_values["value_type"],
        valid_from=valid_from,
        valid_to=valid_to,
        authority=string_values["authority"],
        status=expected_status,
        supersedes=supersedes,
    )


def _claim_datetime(value: object) -> datetime:
    if not isinstance(value, str):
        raise ProjectionError()
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise ProjectionError() from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ProjectionError()
    return parsed.astimezone(UTC)


def _trust(event: StoredEvent) -> MemoryTrust:
    value = event.metadata.get("trust")
    if not isinstance(value, str):
        raise ProjectionError()
    try:
        return MemoryTrust(value)
    except (TypeError, ValueError):
        raise ProjectionError() from None


def _timestamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="microseconds")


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


def _claim_from_row(row: sqlite3.Row) -> ClaimRecord:
    try:
        value = json.loads(str(row["value_json"]))
    except json.JSONDecodeError:
        raise ProjectionError() from None
    raw_valid_to = row["valid_to"]
    raw_transaction_to = row["transaction_to"]
    raw_supersedes = row["supersedes"]
    return ClaimRecord(
        claim_id=str(row["claim_id"]),
        namespace=str(row["namespace"]),
        subject_id=str(row["subject_id"]),
        predicate=str(row["predicate"]),
        value=value,
        value_type=str(row["value_type"]),
        valid_from=datetime.fromisoformat(str(row["valid_from"])),
        valid_to=None if raw_valid_to is None else datetime.fromisoformat(str(raw_valid_to)),
        transaction_from=datetime.fromisoformat(str(row["transaction_from"])),
        transaction_to=(
            None if raw_transaction_to is None else datetime.fromisoformat(str(raw_transaction_to))
        ),
        source_event_id=str(row["source_event_id"]),
        source_event_hash=str(row["source_event_hash"]),
        epoch_id=str(row["epoch_id"]),
        ledger_position=int(row["ledger_position"]),
        actor_id=str(row["actor_id"]),
        source_type=SourceType(str(row["source_type"])),
        trust=MemoryTrust(str(row["trust"])),
        authority=str(row["authority"]),
        status=ClaimStatus(str(row["status"])),
        supersedes=None if raw_supersedes is None else str(raw_supersedes),
    )


def _encode_vector(vector: tuple[float, ...]) -> bytes:
    return struct.pack(f"<{len(vector)}d", *vector)


def _decode_vector(value: object, dimensions: int) -> tuple[float, ...]:
    if not isinstance(value, bytes) or len(value) != dimensions * 8:
        raise ProjectionError()
    try:
        return struct.unpack(f"<{dimensions}d", value)
    except struct.error:
        raise ProjectionError() from None


def _dot(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    if len(left) != len(right):
        return 0.0
    return sum(a * b for a, b in zip(left, right, strict=True))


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


def _scope_token(namespace: str) -> str:
    return hashlib.sha256(namespace.encode("utf-8")).hexdigest()
