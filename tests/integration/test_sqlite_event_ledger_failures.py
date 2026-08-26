from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from agent_context_engine import (
    DOMAIN_SEPARATOR,
    GENESIS_HASH,
    DuplicateEventError,
    EventEnvelope,
    IntegrityReason,
    LedgerIntegrityError,
    LedgerUnavailableError,
    SourceType,
    SQLiteEventLedger,
    canonical_serialize,
)
from agent_context_engine.store import sqlite_ledger as sqlite_ledger_module

BASE_TIME = datetime(2026, 8, 22, 4, 30, tzinfo=UTC)
NAMESPACE_A = "org:acme/project:alpha"
NAMESPACE_B = "org:acme/project:beta"


def make_event(
    event_id: str,
    *,
    namespace: str = NAMESPACE_A,
    content: object = "deployment observation",
    event_time: datetime = BASE_TIME,
) -> EventEnvelope:
    return EventEnvelope(
        schema_version="1",
        id=event_id,
        namespace=namespace,
        event_type="observation",
        actor_id="deployment-health-check",
        content=content,
        source_type=SourceType.TOOL,
        event_time=event_time,
        transaction_time=BASE_TIME + timedelta(hours=4),
        metadata={"tool_call_id": event_id},
    )


@pytest.mark.parametrize("epoch_id", [None, 7, "", " ", "\ud800"])
def test_constructor_rejects_an_invalid_epoch_id(tmp_path: Path, epoch_id: object) -> None:
    with pytest.raises((TypeError, ValueError), match="epoch_id"):
        SQLiteEventLedger(tmp_path / "ledger.sqlite3", epoch_id=epoch_id)


def test_constructor_wraps_a_malformed_sqlite_database(tmp_path: Path) -> None:
    database = tmp_path / "malformed.sqlite3"
    database.write_bytes(b"this is not a SQLite database")

    with pytest.raises(LedgerUnavailableError):
        SQLiteEventLedger(database)


def test_constructor_closes_connection_when_interrupted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = tmp_path / "ledger.sqlite3"
    real_connect = sqlite_ledger_module.sqlite3.connect
    real_connection = real_connect(database, isolation_level=None, check_same_thread=False)

    class InterruptingConnection:
        @property
        def row_factory(self) -> Any:
            return real_connection.row_factory

        @row_factory.setter
        def row_factory(self, value: Any) -> None:
            real_connection.row_factory = value

        def execute(
            self,
            sql: str,
            parameters: tuple[object, ...] = (),
        ) -> sqlite3.Cursor:
            if sql == "PRAGMA foreign_keys = ON":
                raise KeyboardInterrupt
            return real_connection.execute(sql, parameters)

        def close(self) -> None:
            real_connection.close()

    monkeypatch.setattr(
        sqlite_ledger_module.sqlite3,
        "connect",
        lambda *args, **kwargs: InterruptingConnection(),
    )

    with pytest.raises(KeyboardInterrupt):
        SQLiteEventLedger(database)

    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        real_connection.execute("SELECT 1")


def test_epoch_property_and_context_manager_close_the_ledger(tmp_path: Path) -> None:
    database = tmp_path / "ledger.sqlite3"

    with SQLiteEventLedger(database, epoch_id="epoch-a") as ledger:
        assert ledger.epoch_id == "epoch-a"
        ledger.append(make_event("evt-0001"), idempotency_key="delivery-0001")

    with pytest.raises(LedgerUnavailableError):
        ledger.verify(namespace=NAMESPACE_A)


def test_close_is_idempotent_and_all_operations_fail_after_close(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")
    ledger.close()
    ledger.close()

    operations = (
        lambda: ledger.append(make_event("evt-0001"), idempotency_key="delivery-0001"),
        lambda: ledger.get(namespace=NAMESPACE_A, event_id="evt-0001"),
        lambda: ledger.replay(namespace=NAMESPACE_A),
        lambda: ledger.verify(namespace=NAMESPACE_A),
    )
    for operation in operations:
        with pytest.raises(LedgerUnavailableError):
            operation()


def test_append_rejects_a_non_event_value(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")

    with pytest.raises(TypeError, match="EventEnvelope"):
        ledger.append("not-an-event", idempotency_key="delivery-0001")


@pytest.mark.parametrize(
    ("operation", "field"),
    [
        ("get_namespace", "namespace"),
        ("get_event_id", "event_id"),
        ("replay", "namespace"),
        ("verify", "namespace"),
    ],
)
@pytest.mark.parametrize("invalid", [None, 12, "", " ", "\ud800"])
def test_lookup_and_replay_reject_invalid_identifiers(
    tmp_path: Path,
    operation: str,
    field: str,
    invalid: object,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")

    with pytest.raises((TypeError, ValueError), match=field):
        if operation == "get_namespace":
            ledger.get(namespace=invalid, event_id="evt-0001")
        elif operation == "get_event_id":
            ledger.get(namespace=NAMESPACE_A, event_id=invalid)
        elif operation == "replay":
            ledger.replay(namespace=invalid)
        else:
            ledger.verify(namespace=invalid)


def test_empty_chain_replays_and_verifies_cleanly(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")

    assert list(ledger.replay(namespace=NAMESPACE_A)) == []
    assert ledger.verify(namespace=NAMESPACE_A) is True


@pytest.mark.parametrize("after_position", [True, 1.5, -1])
def test_replay_from_rejects_invalid_positions(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
    after_position: object,
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")

    with pytest.raises((TypeError, ValueError), match="after_position"):
        ledger.replay_from(
            namespace=NAMESPACE_A,
            after_position=after_position,
            previous_hash=GENESIS_HASH,
        )


@pytest.mark.parametrize("previous_hash", [None, "short", "z" * 64])
def test_replay_from_rejects_invalid_checkpoint_hashes(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
    previous_hash: object,
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")

    with pytest.raises((TypeError, ValueError), match="previous_hash"):
        ledger.replay_from(
            namespace=NAMESPACE_A,
            after_position=0,
            previous_hash=previous_hash,
        )


@pytest.mark.parametrize(
    ("after_position", "previous_hash"),
    [(1, GENESIS_HASH), (0, "f" * 64)],
)
def test_replay_from_rejects_a_nonempty_checkpoint_for_an_empty_ledger(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
    after_position: int,
    previous_hash: str,
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")

    with pytest.raises(LedgerIntegrityError) as raised:
        ledger.replay_from(
            namespace=NAMESPACE_A,
            after_position=after_position,
            previous_hash=previous_hash,
        )

    assert raised.value.reason is IntegrityReason.HEAD_MISMATCH


def test_replay_from_rejects_missing_head_and_checkpoint_ahead_of_head(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledger = ledger_factory(database)
    ledger.append(make_event("evt-0001"), idempotency_key="delivery-0001")
    _execute(database, "DELETE FROM ledger_heads")

    with pytest.raises(LedgerIntegrityError) as missing:
        ledger.replay_from(
            namespace=NAMESPACE_A,
            after_position=0,
            previous_hash=GENESIS_HASH,
        )
    assert missing.value.reason is IntegrityReason.HEAD_MISMATCH

    _execute(
        database,
        "INSERT INTO ledger_heads (namespace, epoch_id, position, event_hash) VALUES (?, ?, ?, ?)",
        (NAMESPACE_A, ledger.epoch_id, 1, "f" * 64),
    )
    with pytest.raises(LedgerIntegrityError) as ahead:
        ledger.replay_from(
            namespace=NAMESPACE_A,
            after_position=2,
            previous_hash="f" * 64,
        )
    assert ahead.value.reason is IntegrityReason.HEAD_MISMATCH


def test_replay_from_requires_genesis_for_position_zero_and_matching_checkpoint(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")
    stored = ledger.append(make_event("evt-0001"), idempotency_key="delivery-0001")

    with pytest.raises(LedgerIntegrityError) as genesis:
        ledger.replay_from(
            namespace=NAMESPACE_A,
            after_position=0,
            previous_hash="f" * 64,
        )
    assert genesis.value.reason is IntegrityReason.PREDECESSOR_MISMATCH

    with pytest.raises(LedgerIntegrityError) as checkpoint:
        ledger.replay_from(
            namespace=NAMESPACE_A,
            after_position=1,
            previous_hash="f" * 64,
        )
    assert checkpoint.value.reason is IntegrityReason.PREDECESSOR_MISMATCH
    assert stored.event_hash != "f" * 64


@pytest.mark.parametrize(
    ("tamper", "expected_reason"),
    [
        ("position_gap", IntegrityReason.POSITION_GAP),
        ("predecessor", IntegrityReason.PREDECESSOR_MISMATCH),
        ("event_id", IntegrityReason.EVENT_ID_MISMATCH),
        ("scope", IntegrityReason.SCOPE_MISMATCH),
        ("hash", IntegrityReason.HASH_MISMATCH),
        ("head", IntegrityReason.HEAD_MISMATCH),
    ],
)
def test_replay_from_rejects_tampered_suffixes(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
    tamper: str,
    expected_reason: IntegrityReason,
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledger = ledger_factory(database)
    first = ledger.append(make_event("evt-0001"), idempotency_key="delivery-0001")
    ledger.append(make_event("evt-0002"), idempotency_key="delivery-0002")
    if tamper == "position_gap":
        _execute(database, "UPDATE ledger_events SET position = 3 WHERE position = 2")
        _execute(database, "UPDATE ledger_heads SET position = 3")
    elif tamper == "predecessor":
        _execute(
            database, "UPDATE ledger_events SET previous_hash = ? WHERE position = 2", ("f" * 64,)
        )
    elif tamper == "event_id":
        _execute(database, "UPDATE ledger_events SET event_id = 'indexed-other' WHERE position = 2")
    elif tamper == "scope":
        replacement = make_event("evt-0002", namespace=NAMESPACE_B)
        _execute(
            database,
            "UPDATE ledger_events SET canonical_bytes = ? WHERE position = 2",
            (canonical_serialize(replacement),),
        )
    elif tamper == "hash":
        _execute(
            database, "UPDATE ledger_events SET event_hash = ? WHERE position = 2", ("f" * 64,)
        )
        _execute(database, "UPDATE ledger_heads SET event_hash = ?", ("f" * 64,))
    else:
        _execute(database, "UPDATE ledger_heads SET position = 3")

    with pytest.raises(LedgerIntegrityError) as raised:
        ledger.replay_from(
            namespace=NAMESPACE_A,
            after_position=1,
            previous_hash=first.event_hash,
        )

    assert raised.value.reason is expected_reason


def test_idempotent_append_rejects_an_impossible_missing_verified_head(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")
    event = make_event("evt-0001")
    ledger.append(event, idempotency_key="delivery-0001")
    monkeypatch.setattr(ledger, "_append_head", lambda connection, namespace: (None, 1))

    with pytest.raises(LedgerIntegrityError) as raised:
        ledger.append(event, idempotency_key="delivery-0001")

    assert raised.value.reason is IntegrityReason.HEAD_MISMATCH


def test_same_connection_head_mismatch_falls_back_to_full_verification(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")
    ledger.append(make_event("evt-0001"), idempotency_key="delivery-0001")
    ledger._connection.execute("UPDATE ledger_heads SET event_hash = ?", ("f" * 64,))

    with pytest.raises(LedgerIntegrityError) as raised:
        ledger.append(make_event("evt-0002"), idempotency_key="delivery-0002")

    assert raised.value.reason is IntegrityReason.HEAD_MISMATCH


def test_missing_sqlite_scalar_row_is_an_explicit_database_error() -> None:
    with pytest.raises(sqlite3.DatabaseError, match="expected one SQLite scalar row"):
        sqlite_ledger_module._first_value(None)


def test_nested_list_content_round_trips_through_sqlite(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")
    event = make_event(
        "evt-nested",
        content={"steps": ["inspect", {"result": [True, None, 42]}]},
    )

    stored = ledger.append(event, idempotency_key="delivery-nested")
    replayed = list(ledger.replay(namespace=NAMESPACE_A))

    assert stored.content == event.content
    assert replayed == [stored]


def test_duplicate_event_id_rolls_back_without_advancing_the_head(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")
    original = ledger.append(make_event("evt-0001"), idempotency_key="delivery-0001")

    with pytest.raises(DuplicateEventError):
        ledger.append(
            make_event("evt-0001", content="different canonical event"),
            idempotency_key="delivery-0002",
        )

    assert list(ledger.replay(namespace=NAMESPACE_A)) == [original]


def test_sqlite_failure_after_event_insert_rolls_back_the_append(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledger = ledger_factory(database)
    _execute(
        database,
        """
        CREATE TRIGGER reject_head_insert
        BEFORE INSERT ON ledger_heads
        BEGIN
            SELECT RAISE(ABORT, 'forced head failure');
        END
        """,
    )

    with pytest.raises(LedgerUnavailableError):
        ledger.append(make_event("evt-0001"), idempotency_key="delivery-0001")

    _execute(database, "DROP TRIGGER reject_head_insert")
    assert list(ledger.replay(namespace=NAMESPACE_A)) == []


def test_unexpected_append_failure_rolls_back_both_event_and_head(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledger = ledger_factory(database)

    def fail_stored_event(**_: object) -> None:
        raise RuntimeError("forced StoredEvent construction failure")

    with monkeypatch.context() as patch:
        patch.setattr(sqlite_ledger_module, "StoredEvent", fail_stored_event)
        with pytest.raises(RuntimeError, match="forced StoredEvent"):
            ledger.append(make_event("evt-0001"), idempotency_key="delivery-0001")

    assert list(ledger.replay(namespace=NAMESPACE_A)) == []


def test_read_database_failure_is_wrapped(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledger = ledger_factory(database)
    _execute(database, "DROP TABLE ledger_events")

    with pytest.raises(LedgerUnavailableError):
        ledger.replay(namespace=NAMESPACE_A)


@pytest.mark.parametrize(
    "tamper_kind",
    [
        "missing_domain",
        "invalid_utf8",
        "invalid_json",
        "non_object_payload",
        "missing_field",
        "timestamp_not_string",
        "timestamp_not_utc_z",
        "noncanonical_json",
    ],
)
def test_canonical_byte_tampering_fails_closed(
    tmp_path: Path,
    tamper_kind: str,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledger = ledger_factory(database)
    event = make_event("evt-0001")
    ledger.append(event, idempotency_key="delivery-0001")
    corrupted = _corrupted_canonical_bytes(event, tamper_kind)
    _execute(
        database,
        "UPDATE ledger_events SET canonical_bytes = ? WHERE event_id = ?",
        (corrupted, event.id),
    )

    with pytest.raises(LedgerIntegrityError) as raised:
        ledger.verify(namespace=NAMESPACE_A)

    assert raised.value.reason is IntegrityReason.CANONICAL_BYTES_MISMATCH
    assert raised.value.location.event_id == event.id


def test_canonical_namespace_mismatch_is_rejected_before_hash_verification(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledger = ledger_factory(database)
    event = make_event("evt-0001")
    ledger.append(event, idempotency_key="delivery-0001")
    mismatched_bytes = canonical_serialize(make_event(event.id, namespace=NAMESPACE_B))
    _execute(
        database,
        "UPDATE ledger_events SET canonical_bytes = ? WHERE event_id = ?",
        (mismatched_bytes, event.id),
    )

    with pytest.raises(LedgerIntegrityError) as raised:
        ledger.verify(namespace=NAMESPACE_A)

    assert raised.value.reason is IntegrityReason.SCOPE_MISMATCH


@pytest.mark.parametrize(
    ("column", "value", "verify_namespace", "expected_reason"),
    [
        ("position", 2, NAMESPACE_A, IntegrityReason.POSITION_GAP),
        ("previous_hash", "1" * 64, NAMESPACE_A, IntegrityReason.PREDECESSOR_MISMATCH),
        ("event_id", "evt-index-tampered", NAMESPACE_A, IntegrityReason.EVENT_ID_MISMATCH),
        ("namespace", NAMESPACE_B, NAMESPACE_B, IntegrityReason.SCOPE_MISMATCH),
    ],
)
def test_event_row_tampering_reports_the_exact_integrity_reason(
    tmp_path: Path,
    column: str,
    value: object,
    verify_namespace: str,
    expected_reason: IntegrityReason,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledger = ledger_factory(database)
    ledger.append(make_event("evt-0001"), idempotency_key="delivery-0001")
    _update_event_column(database, column=column, value=value)

    with pytest.raises(LedgerIntegrityError) as raised:
        ledger.verify(namespace=verify_namespace)

    assert raised.value.reason is expected_reason


def test_defensive_row_scope_check_rejects_a_mismatched_driver_row(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")
    ledger.append(make_event("evt-0001"), idempotency_key="delivery-0001")

    def mismatched_scope_row_factory(
        cursor: sqlite3.Cursor, row: tuple[object, ...]
    ) -> dict[str, object]:
        assert cursor.description is not None
        result = {
            description[0]: value
            for description, value in zip(cursor.description, row, strict=True)
        }
        if "canonical_bytes" in result:
            result["namespace"] = NAMESPACE_B
        return result

    ledger._connection.row_factory = mismatched_scope_row_factory

    with pytest.raises(LedgerIntegrityError) as raised:
        ledger.verify(namespace=NAMESPACE_A)

    assert raised.value.reason is IntegrityReason.SCOPE_MISMATCH


@pytest.mark.parametrize(
    ("operation", "failing_sql"),
    [
        ("append", "INSERT INTO ledger_events"),
        ("verify", "ORDER BY position ASC"),
    ],
)
def test_transaction_database_errors_are_redacted(
    tmp_path: Path,
    operation: str,
    failing_sql: str,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    ledger = ledger_factory(tmp_path / "customer-secret-ledger.sqlite3")
    if operation == "verify":
        ledger.append(make_event("evt-0001"), idempotency_key="delivery-0001")
    ledger._connection = _FailingConnection(ledger._connection, failing_sql=failing_sql)

    with pytest.raises(LedgerUnavailableError) as raised:
        if operation == "append":
            ledger.append(make_event("evt-0001"), idempotency_key="delivery-0001")
        else:
            ledger.verify(namespace=NAMESPACE_A)

    assert raised.value.operation == operation
    assert "customer-secret" not in str(raised.value)


@pytest.mark.parametrize("operation", ["append", "verify"])
def test_transaction_rolls_back_when_the_operation_is_interrupted(
    tmp_path: Path,
    operation: str,
    monkeypatch: pytest.MonkeyPatch,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")

    with monkeypatch.context() as patch:
        patch.setattr(
            ledger,
            "_verified_events",
            lambda *_: (_ for _ in ()).throw(KeyboardInterrupt),
        )
        with pytest.raises(KeyboardInterrupt):
            if operation == "append":
                ledger.append(make_event("evt-0001"), idempotency_key="delivery-0001")
            else:
                ledger.verify(namespace=NAMESPACE_A)

    assert ledger._connection.in_transaction is False
    assert ledger.verify(namespace=NAMESPACE_A) is True


def test_retained_head_without_event_rows_is_detected(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledger = ledger_factory(database)
    ledger.append(make_event("evt-0001"), idempotency_key="delivery-0001")
    _execute(database, "DELETE FROM ledger_events")

    with pytest.raises(LedgerIntegrityError) as raised:
        ledger.verify(namespace=NAMESPACE_A)

    assert raised.value.reason is IntegrityReason.HEAD_MISMATCH


@pytest.mark.parametrize("head_tamper", ["missing", "position", "hash"])
def test_chain_head_tampering_is_detected(
    tmp_path: Path,
    head_tamper: str,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledger = ledger_factory(database)
    ledger.append(make_event("evt-0001"), idempotency_key="delivery-0001")
    if head_tamper == "missing":
        _execute(database, "DELETE FROM ledger_heads")
    elif head_tamper == "position":
        _execute(database, "UPDATE ledger_heads SET position = 2")
    else:
        _execute(database, "UPDATE ledger_heads SET event_hash = ?", ("f" * 64,))

    with pytest.raises(LedgerIntegrityError) as raised:
        ledger.verify(namespace=NAMESPACE_A)

    assert raised.value.reason is IntegrityReason.HEAD_MISMATCH


def test_same_namespace_concurrent_appends_preserve_one_contiguous_chain(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledgers = [ledger_factory(database) for _ in range(8)]

    def append_one(index: int) -> object:
        ledger = ledgers[index % len(ledgers)]
        return ledger.append(
            make_event(
                f"evt-{index:03d}",
                event_time=BASE_TIME + timedelta(microseconds=index),
            ),
            idempotency_key=f"delivery-{index:03d}",
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        appended = list(pool.map(append_one, range(32)))

    replayed = list(ledgers[0].replay(namespace=NAMESPACE_A))
    assert sorted(event.position for event in appended) == list(range(1, 33))
    assert [event.position for event in replayed] == list(range(1, 33))
    assert len({event.event_hash for event in replayed}) == 32
    assert ledgers[0].verify(namespace=NAMESPACE_A) is True


def _execute(database: Path, sql: str, parameters: tuple[object, ...] = ()) -> None:
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(sql, parameters)


class _FailingConnection:
    def __init__(self, connection: sqlite3.Connection, *, failing_sql: str) -> None:
        self._connection = connection
        self._failing_sql = failing_sql

    def execute(self, sql: str, parameters: tuple[object, ...] = ()) -> sqlite3.Cursor:
        if self._failing_sql in sql:
            raise sqlite3.OperationalError("secret backend diagnostic")
        return self._connection.execute(sql, parameters)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._connection, name)


def _update_event_column(database: Path, *, column: str, value: object) -> None:
    allowed_columns = {"position", "previous_hash", "event_id", "namespace"}
    assert column in allowed_columns
    _execute(database, f"UPDATE ledger_events SET {column} = ?", (value,))


def _corrupted_canonical_bytes(event: EventEnvelope, tamper_kind: str) -> bytes:
    canonical = canonical_serialize(event)
    if tamper_kind == "missing_domain":
        return canonical[len(DOMAIN_SEPARATOR) :]
    if tamper_kind == "invalid_utf8":
        return DOMAIN_SEPARATOR + b"\xff"
    if tamper_kind == "invalid_json":
        return DOMAIN_SEPARATOR + b"{"
    if tamper_kind == "non_object_payload":
        return DOMAIN_SEPARATOR + b"[]"
    if tamper_kind == "noncanonical_json":
        return canonical + b" "

    payload: dict[str, Any] = json.loads(canonical[len(DOMAIN_SEPARATOR) :])
    if tamper_kind == "missing_field":
        payload.pop("content")
    elif tamper_kind == "timestamp_not_string":
        payload["event_time"] = 123
    elif tamper_kind == "timestamp_not_utc_z":
        payload["event_time"] = "2026-08-22T10:00:00.000000+05:30"
    else:  # pragma: no cover - exhaustive parametrization above
        raise AssertionError(f"unknown tamper kind: {tamper_kind}")
    return DOMAIN_SEPARATOR + json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
