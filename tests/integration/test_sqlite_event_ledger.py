from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from agent_context_engine import (
    GENESIS_HASH,
    EventEnvelope,
    EventNotFoundError,
    IdempotencyConflictError,
    LedgerIntegrityError,
    SourceType,
    SQLiteEventLedger,
    canonical_serialize,
    compute_event_hash,
)

UTC = UTC
BASE_TIME = datetime(2026, 8, 22, 4, 30, tzinfo=UTC)
NAMESPACE_A = "org:acme/project:alpha"
NAMESPACE_B = "org:acme/project:beta"


def make_event(
    event_id: str,
    *,
    namespace: str = NAMESPACE_A,
    content: str = "deployment observation",
    **overrides: object,
) -> EventEnvelope:
    values: dict[str, object] = {
        "schema_version": "1",
        "id": event_id,
        "namespace": namespace,
        "event_type": "observation",
        "actor_id": "deployment-health-check",
        "content": content,
        "source_type": SourceType.TOOL,
        "event_time": BASE_TIME,
        "transaction_time": BASE_TIME + timedelta(seconds=1),
        "metadata": {"tool_call_id": "health-check-1842"},
    }
    values.update(overrides)
    return EventEnvelope(**values)


def test_ledger_finalizer_closes_connection(tmp_path: Path) -> None:
    ledger = SQLiteEventLedger(tmp_path / "ledger.sqlite3")
    connection = ledger._connection

    ledger.__del__()

    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        connection.execute("SELECT 1")


def test_sqlite_append_persists_a_chained_canonical_event(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledger = ledger_factory(database, epoch_id="epoch-1")
    event = make_event("evt-0001")

    stored = ledger.append(event, idempotency_key="delivery-0001")

    assert database.is_file()
    assert stored.id == event.id
    assert stored.namespace == event.namespace
    assert stored.epoch_id == "epoch-1"
    assert stored.position == 1
    assert stored.previous_hash == GENESIS_HASH
    assert stored.event_hash == compute_event_hash(event, GENESIS_HASH)
    assert canonical_serialize(stored) == canonical_serialize(event)
    assert ledger.get(namespace=NAMESPACE_A, event_id=event.id) == stored
    assert ledger.verify(namespace=NAMESPACE_A) is True


def test_duplicate_delivery_is_idempotent_within_a_namespace(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")
    event = make_event("evt-0001")

    first = ledger.append(event, idempotency_key="delivery-0001")
    duplicate = ledger.append(event, idempotency_key="delivery-0001")

    assert duplicate == first
    assert list(ledger.replay(namespace=NAMESPACE_A)) == [first]


@pytest.mark.parametrize(
    "changes",
    [
        {"event_id": "evt-0002"},
        {"event_type": "tool_result"},
        {"actor_id": "another-tool"},
        {"content": "different content"},
        {"source_type": SourceType.SYSTEM},
        {"event_time": BASE_TIME + timedelta(microseconds=1)},
        {"transaction_time": BASE_TIME + timedelta(seconds=2)},
        {"metadata": {"tool_call_id": "different-call"}},
    ],
)
def test_same_idempotency_key_rejects_any_conflicting_immutable_field(
    tmp_path: Path,
    changes: dict[str, object],
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")
    original = make_event("evt-0001")
    changed_fields = dict(changes)
    changed_id = changed_fields.pop("event_id", "evt-0001")
    conflicting = make_event(changed_id, **changed_fields)
    first = ledger.append(original, idempotency_key="delivery-0001")

    with pytest.raises(IdempotencyConflictError):
        ledger.append(conflicting, idempotency_key="delivery-0001")

    assert list(ledger.replay(namespace=NAMESPACE_A)) == [first]


def test_idempotency_key_must_be_non_empty(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")

    with pytest.raises(ValueError, match="idempotency_key"):
        ledger.append(make_event("evt-0001"), idempotency_key=" ")


def test_each_namespace_has_an_independent_genesis_and_hash_chain(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")

    a1 = ledger.append(
        make_event("evt-a1", namespace=NAMESPACE_A),
        idempotency_key="shared-delivery-key",
    )
    b1 = ledger.append(
        make_event("evt-b1", namespace=NAMESPACE_B),
        idempotency_key="shared-delivery-key",
    )
    a2 = ledger.append(
        make_event("evt-a2", namespace=NAMESPACE_A),
        idempotency_key="delivery-a2",
    )
    b2 = ledger.append(
        make_event("evt-b2", namespace=NAMESPACE_B),
        idempotency_key="delivery-b2",
    )

    assert (a1.position, b1.position, a2.position, b2.position) == (1, 1, 2, 2)
    assert a1.previous_hash == GENESIS_HASH
    assert b1.previous_hash == GENESIS_HASH
    assert a2.previous_hash == a1.event_hash
    assert b2.previous_hash == b1.event_hash
    assert [event.id for event in ledger.replay(namespace=NAMESPACE_A)] == [
        "evt-a1",
        "evt-a2",
    ]
    assert [event.id for event in ledger.replay(namespace=NAMESPACE_B)] == [
        "evt-b1",
        "evt-b2",
    ]
    assert ledger.verify(namespace=NAMESPACE_A) is True
    assert ledger.verify(namespace=NAMESPACE_B) is True


def test_replay_is_deterministic_and_uses_append_order_not_event_time(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")
    appended_ids = ["evt-late", "evt-early", "evt-middle"]
    event_times = [
        BASE_TIME + timedelta(hours=2),
        BASE_TIME,
        BASE_TIME + timedelta(hours=1),
    ]
    for event_id, event_time in zip(appended_ids, event_times, strict=True):
        ledger.append(
            make_event(
                event_id,
                event_time=event_time,
                transaction_time=BASE_TIME + timedelta(hours=3),
            ),
            idempotency_key=f"delivery-{event_id}",
        )

    first_replay = list(ledger.replay(namespace=NAMESPACE_A))
    second_replay = list(ledger.replay(namespace=NAMESPACE_A))

    assert [event.id for event in first_replay] == appended_ids
    assert second_replay == first_replay


def test_chain_verification_and_replay_detect_persisted_tampering(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledger = ledger_factory(database)
    ledger.append(make_event("evt-0001"), idempotency_key="delivery-0001")
    ledger.append(make_event("evt-0002"), idempotency_key="delivery-0002")
    _overwrite_persisted_event_hash(database, event_id="evt-0001")

    with pytest.raises(LedgerIntegrityError):
        ledger.verify(namespace=NAMESPACE_A)
    with pytest.raises(LedgerIntegrityError):
        list(ledger.replay(namespace=NAMESPACE_A))


def test_cross_namespace_lookup_fails_as_not_found(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")
    stored = ledger.append(
        make_event("evt-private", namespace=NAMESPACE_A),
        idempotency_key="delivery-private",
    )

    with pytest.raises(EventNotFoundError):
        ledger.get(namespace=NAMESPACE_B, event_id=stored.id)
    with pytest.raises(EventNotFoundError):
        ledger.get(namespace=NAMESPACE_A, event_id="evt-does-not-exist")


def _overwrite_persisted_event_hash(database: Path, *, event_id: str) -> None:
    """Simulate an out-of-band database edit without assuming a table name."""
    with closing(sqlite3.connect(database)) as connection, connection:
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        for (table,) in tables:
            quoted_table = table.replace('"', '""')
            columns = {
                row[1]
                for row in connection.execute(f'PRAGMA table_info("{quoted_table}")').fetchall()
            }
            id_column = "event_id" if "event_id" in columns else "id"
            if id_column not in columns or "event_hash" not in columns:
                continue
            cursor = connection.execute(
                f'UPDATE "{quoted_table}" SET event_hash = ? WHERE "{id_column}" = ?',
                ("f" * 64, event_id),
            )
            if cursor.rowcount == 1:
                return

    raise AssertionError("No persisted event hash was found to tamper with")
