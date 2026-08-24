from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest

from agent_context_engine import (
    EventEnvelope,
    LedgerIntegrityError,
    LedgerUnavailableError,
    SourceType,
    SQLiteEventLedger,
)


@pytest.mark.parametrize(
    "defect",
    [
        "non_strict",
        "missing_uniques",
        "missing_position_check",
        "wrong_position_check",
        "extra_event_column",
        "foreign_key",
        "non_binary_unique",
        "unique_conflict_ignore",
        "unique_conflict_replace",
        "schema_comment",
        "partial_schema",
    ],
)
def test_constructor_rejects_an_incompatible_existing_schema(
    tmp_path: Path,
    defect: str,
) -> None:
    database = tmp_path / "customer-secret-ledger.sqlite3"
    _create_incompatible_schema(database, defect)

    with pytest.raises(LedgerUnavailableError) as raised:
        SQLiteEventLedger(database)

    assert raised.value.code == "LEDGER_UNAVAILABLE"
    assert raised.value.operation == "initialize"
    assert raised.value.path == str(database)
    assert str(database) not in str(raised.value)


@pytest.mark.parametrize("extension", ["trigger", "partial_unique"])
def test_constructor_rejects_unsupported_extensions_to_a_valid_schema(
    tmp_path: Path,
    extension: str,
) -> None:
    database = tmp_path / "ledger.sqlite3"
    with SQLiteEventLedger(database):
        pass
    sql = (
        """
        CREATE TRIGGER observe_events
        BEFORE INSERT ON ledger_events
        BEGIN
            SELECT 1;
        END
        """
        if extension == "trigger"
        else """
        CREATE UNIQUE INDEX partial_event_hash
        ON ledger_events(event_hash)
        WHERE position > 0
        """
    )
    with closing(sqlite3.connect(database)) as connection:
        connection.execute(sql)

    with pytest.raises(LedgerUnavailableError):
        SQLiteEventLedger(database)


def test_constructor_allows_a_non_unique_performance_index(tmp_path: Path) -> None:
    database = tmp_path / "ledger.sqlite3"
    with SQLiteEventLedger(database):
        pass
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE INDEX event_hash_lookup ON ledger_events(event_hash)")

    with SQLiteEventLedger(database) as ledger:
        assert ledger.verify(namespace="org:acme/project:empty") is True


def test_validator_fails_if_a_required_table_disappears(tmp_path: Path) -> None:
    ledger = SQLiteEventLedger(tmp_path / "ledger.sqlite3")
    try:
        ledger._connection.execute("DROP TABLE active_epochs")

        with pytest.raises(ValueError, match="incomplete"):
            ledger._validate_schema()
    finally:
        ledger.close()


@pytest.mark.parametrize("operation", ["append", "replay"])
def test_open_ledger_revalidates_schema_before_each_transaction(
    tmp_path: Path,
    operation: str,
) -> None:
    ledger = SQLiteEventLedger(tmp_path / "ledger.sqlite3")
    try:
        _add_ignore_trigger(ledger)

        with pytest.raises(LedgerUnavailableError) as raised:
            if operation == "append":
                ledger.append(_event("evt-0001"), idempotency_key="delivery-0001")
            else:
                list(ledger.replay(namespace="org:acme/project:alpha"))

        assert raised.value.operation == operation
    finally:
        ledger.close()


def test_ignored_event_insert_rolls_back_if_schema_recheck_is_bypassed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ledger = SQLiteEventLedger(tmp_path / "ledger.sqlite3")
    try:
        _add_ignore_trigger(ledger)
        monkeypatch.setattr(ledger, "_validate_schema", lambda: None)

        with pytest.raises(LedgerIntegrityError) as raised:
            ledger.append(_event("evt-0001"), idempotency_key="delivery-0001")

        assert raised.value.reason == "WRITE_MISMATCH"
        assert ledger._connection.execute("SELECT COUNT(*) FROM ledger_events").fetchone()[0] == 0
        assert ledger._connection.execute("SELECT COUNT(*) FROM ledger_heads").fetchone()[0] == 0
        assert ledger._connection.execute("SELECT COUNT(*) FROM active_epochs").fetchone()[0] == 0
    finally:
        ledger.close()


def _create_incompatible_schema(database: Path, defect: str) -> None:
    strict = "" if defect == "non_strict" else " STRICT"
    event_uniques = (
        ""
        if defect == "missing_uniques"
        else """
        , UNIQUE (namespace, epoch_id, event_id)
        , UNIQUE (namespace, idempotency_key)
    """
    )
    if defect == "missing_position_check":
        position_check = ""
    elif defect == "wrong_position_check":
        position_check = " CHECK (position >= 1)"
    else:
        position_check = " CHECK (position > 0)"
    extra_column = ", unexpected TEXT" if defect == "extra_event_column" else ""
    foreign_key = " REFERENCES active_epochs(namespace)" if defect == "foreign_key" else ""
    schema_comment = " /* unsupported */" if defect == "schema_comment" else ""
    if defect == "non_binary_unique":
        event_uniques = """
            , UNIQUE (namespace, epoch_id, event_id)
        """
    elif defect in {"unique_conflict_ignore", "unique_conflict_replace"}:
        conflict_policy = "IGNORE" if defect.endswith("ignore") else "REPLACE"
        event_uniques = f"""
            , UNIQUE (namespace, epoch_id, event_id) ON CONFLICT {conflict_policy}
            , UNIQUE (namespace, idempotency_key)
        """
    events = f"""
        CREATE TABLE ledger_events (
            namespace TEXT NOT NULL{foreign_key},
            epoch_id TEXT NOT NULL,
            position INTEGER NOT NULL{position_check},
            event_id TEXT NOT NULL,
            idempotency_key TEXT NOT NULL,
            canonical_bytes BLOB NOT NULL,
            previous_hash TEXT NOT NULL,
            event_hash TEXT NOT NULL{extra_column},
            PRIMARY KEY (namespace, epoch_id, position){schema_comment}
            {event_uniques}
        ){strict};
    """
    remaining = (
        ""
        if defect == "partial_schema"
        else f"""
        CREATE TABLE ledger_heads (
            namespace TEXT NOT NULL,
            epoch_id TEXT NOT NULL,
            position INTEGER NOT NULL CHECK (position > 0),
            event_hash TEXT NOT NULL,
            PRIMARY KEY (namespace, epoch_id)
        ){strict};

        CREATE TABLE active_epochs (
            namespace TEXT PRIMARY KEY,
            epoch_id TEXT NOT NULL
        ){strict};
    """
    )
    if defect == "non_binary_unique":
        remaining += """
            CREATE UNIQUE INDEX idempotency_nocase
            ON ledger_events(namespace COLLATE NOCASE, idempotency_key);
        """
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript(events + remaining)


def _add_ignore_trigger(ledger: SQLiteEventLedger) -> None:
    ledger._connection.executescript(
        """
        CREATE TRIGGER ignore_event_insert
        BEFORE INSERT ON ledger_events
        BEGIN
            SELECT RAISE(IGNORE);
        END;
        """
    )


def _event(event_id: str) -> EventEnvelope:
    timestamp = datetime(2026, 8, 24, tzinfo=UTC)
    return EventEnvelope(
        schema_version="1",
        id=event_id,
        namespace="org:acme/project:alpha",
        event_type="observation",
        actor_id="trusted-harness",
        content={"status": "healthy"},
        source_type=SourceType.TOOL,
        event_time=timestamp,
        transaction_time=timestamp,
        metadata={},
    )
