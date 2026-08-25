from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest

from agent_context_engine import (
    EventEnvelope,
    IntegrityReason,
    LedgerIntegrityError,
    SourceType,
    SQLiteEventLedger,
    canonical_serialize,
)

BASE_TIME = datetime(2026, 8, 24, 4, 30, tzinfo=UTC)
NAMESPACE = "org:acme/project:append-preflight"


def make_event(event_id: str, *, content: object = "observation") -> EventEnvelope:
    return EventEnvelope(
        schema_version="1",
        id=event_id,
        namespace=NAMESPACE,
        event_type="observation",
        actor_id="deployment-health-check",
        content=content,
        source_type=SourceType.TOOL,
        event_time=BASE_TIME,
        transaction_time=BASE_TIME,
        metadata={},
    )


def test_append_rejects_retained_head_with_missing_tail_and_writes_nothing(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledger = _seed_two_event_chain(database, ledger_factory)
    _execute(database, "DELETE FROM ledger_events WHERE position = 2")
    corrupted_snapshot = _snapshot(database)

    with pytest.raises(LedgerIntegrityError) as raised:
        ledger.append(make_event("evt-0003"), idempotency_key="delivery-0003")

    assert raised.value.reason is IntegrityReason.HEAD_MISMATCH
    assert _snapshot(database) == corrupted_snapshot


@pytest.mark.parametrize("head_corruption", ["missing", "position", "hash"])
def test_append_rejects_missing_or_tampered_head_and_writes_nothing(
    tmp_path: Path,
    head_corruption: str,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledger = _seed_two_event_chain(database, ledger_factory)
    if head_corruption == "missing":
        _execute(database, "DELETE FROM ledger_heads")
    elif head_corruption == "position":
        _execute(database, "UPDATE ledger_heads SET position = 99")
    else:
        _execute(database, "UPDATE ledger_heads SET event_hash = ?", ("f" * 64,))
    corrupted_snapshot = _snapshot(database)

    with pytest.raises(LedgerIntegrityError) as raised:
        ledger.append(make_event("evt-0003"), idempotency_key="delivery-0003")

    assert raised.value.reason is IntegrityReason.HEAD_MISMATCH
    assert _snapshot(database) == corrupted_snapshot


@pytest.mark.parametrize(
    ("event_corruption", "expected_reason"),
    [
        ("canonical", IntegrityReason.CANONICAL_BYTES_MISMATCH),
        ("hash", IntegrityReason.HASH_MISMATCH),
    ],
)
def test_append_rejects_earlier_event_corruption_and_writes_nothing(
    tmp_path: Path,
    event_corruption: str,
    expected_reason: IntegrityReason,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledger = _seed_two_event_chain(database, ledger_factory)
    if event_corruption == "canonical":
        noncanonical = canonical_serialize(make_event("evt-0001")) + b" "
        _execute(
            database,
            "UPDATE ledger_events SET canonical_bytes = ? WHERE position = 1",
            (noncanonical,),
        )
    else:
        _execute(
            database,
            "UPDATE ledger_events SET event_hash = ? WHERE position = 1",
            ("f" * 64,),
        )
    corrupted_snapshot = _snapshot(database)

    with pytest.raises(LedgerIntegrityError) as raised:
        ledger.append(make_event("evt-0003"), idempotency_key="delivery-0003")

    assert raised.value.reason is expected_reason
    assert _snapshot(database) == corrupted_snapshot


def test_same_connection_reuses_only_its_previously_verified_head(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")
    full_verifications = 0
    original = ledger._verified_events

    def counted_verification(
        connection: sqlite3.Connection,
        namespace: str,
    ) -> tuple[object, ...]:
        nonlocal full_verifications
        full_verifications += 1
        return original(connection, namespace)

    monkeypatch.setattr(ledger, "_verified_events", counted_verification)

    for index in range(20):
        ledger.append(
            make_event(f"evt-{index:04d}"),
            idempotency_key=f"delivery-{index:04d}",
        )

    assert full_verifications == 1
    assert ledger.verify(namespace=NAMESPACE) is True


def _seed_two_event_chain(
    database: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> SQLiteEventLedger:
    ledger = ledger_factory(database)
    ledger.append(make_event("evt-0001"), idempotency_key="delivery-0001")
    ledger.append(make_event("evt-0002"), idempotency_key="delivery-0002")
    return ledger


def _snapshot(database: Path) -> tuple[tuple[tuple[object, ...], ...], ...]:
    with closing(sqlite3.connect(database)) as connection:
        events = tuple(
            connection.execute(
                """
                SELECT namespace, epoch_id, position, event_id, idempotency_key,
                       canonical_bytes, previous_hash, event_hash
                FROM ledger_events
                ORDER BY namespace, epoch_id, position
                """
            ).fetchall()
        )
        heads = tuple(
            connection.execute(
                """
                SELECT namespace, epoch_id, position, event_hash
                FROM ledger_heads
                ORDER BY namespace, epoch_id
                """
            ).fetchall()
        )
        active_epochs = tuple(
            connection.execute(
                """
                SELECT namespace, epoch_id
                FROM active_epochs
                ORDER BY namespace
                """
            ).fetchall()
        )
    return events, heads, active_epochs


def _execute(database: Path, sql: str, parameters: tuple[object, ...] = ()) -> None:
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(sql, parameters)
