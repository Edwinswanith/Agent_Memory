from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier
from typing import Any

import pytest

import agent_context_engine as public_api
from agent_context_engine import (
    DOMAIN_SEPARATOR,
    DuplicateEventError,
    EventEnvelope,
    EventNotFoundError,
    IdempotencyConflictError,
    IntegrityReason,
    LedgerIntegrityError,
    LedgerUnavailableError,
    SourceType,
    SQLiteEventLedger,
    StoredEvent,
    canonical_serialize,
)
from agent_context_engine.store import sqlite_ledger as sqlite_ledger_module

MAX_IDENTIFIER_LENGTH = 512
MAX_JSON_DEPTH = 32
BASE_TIME = datetime(2026, 8, 24, 4, 30, tzinfo=UTC)
NAMESPACE_A = "tenant-private-alpha"
NAMESPACE_B = "tenant-private-beta"


def make_event(
    event_id: str,
    *,
    namespace: str = NAMESPACE_A,
    content: object = "deployment observation",
) -> EventEnvelope:
    return EventEnvelope(
        schema_version="1",
        id=event_id,
        namespace=namespace,
        event_type="observation",
        actor_id="deployment-health-check",
        content=content,
        source_type=SourceType.TOOL,
        event_time=BASE_TIME,
        transaction_time=BASE_TIME,
        metadata={},
    )


def test_fresh_namespaces_atomically_establish_the_instance_epoch(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    epoch_one = ledger_factory(database, epoch_id="epoch-one")
    first = epoch_one.append(
        make_event("evt-a1", namespace=NAMESPACE_A),
        idempotency_key="delivery-a1",
    )
    same_epoch = ledger_factory(database, epoch_id="epoch-one")
    second = same_epoch.append(
        make_event("evt-a2", namespace=NAMESPACE_A),
        idempotency_key="delivery-a2",
    )
    epoch_two = ledger_factory(database, epoch_id="epoch-two")
    independent = epoch_two.append(
        make_event("evt-b1", namespace=NAMESPACE_B),
        idempotency_key="delivery-b1",
    )

    assert (first.epoch_id, second.epoch_id, independent.epoch_id) == (
        "epoch-one",
        "epoch-one",
        "epoch-two",
    )
    assert (first.position, second.position, independent.position) == (1, 2, 1)


def test_ordinary_append_cannot_create_a_second_epoch_for_active_namespace(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    active = ledger_factory(database, epoch_id="epoch-active-secret")
    original = active.append(
        make_event("evt-original-secret"),
        idempotency_key="delivery-original-secret",
    )
    mismatched = ledger_factory(database, epoch_id="epoch-requested-secret")
    error_type = _epoch_conflict_error_type()

    with pytest.raises(error_type) as raised:
        mismatched.append(
            make_event("evt-fork-secret"),
            idempotency_key="delivery-fork-secret",
        )

    _assert_epoch_conflict_diagnostics(raised.value)
    assert list(active.replay(namespace=NAMESPACE_A)) == [original]


@pytest.mark.parametrize("operation", ["get", "replay", "verify"])
def test_reads_must_use_the_persisted_active_epoch(
    tmp_path: Path,
    operation: str,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    active = ledger_factory(database, epoch_id="epoch-active-secret")
    active.append(
        make_event("evt-original-secret"),
        idempotency_key="delivery-original-secret",
    )
    mismatched = ledger_factory(database, epoch_id="epoch-requested-secret")
    error_type = _epoch_conflict_error_type()

    with pytest.raises(error_type) as raised:
        if operation == "get":
            mismatched.get(namespace=NAMESPACE_A, event_id="evt-original-secret")
        elif operation == "replay":
            list(mismatched.replay(namespace=NAMESPACE_A))
        else:
            mismatched.verify(namespace=NAMESPACE_A)

    _assert_epoch_conflict_diagnostics(raised.value)


def test_wrong_epoch_cannot_use_idempotent_retry_to_bypass_active_epoch(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    event = make_event("evt-original-secret")
    active = ledger_factory(database, epoch_id="epoch-active-secret")
    active.append(event, idempotency_key="delivery-stable-secret")
    mismatched = ledger_factory(database, epoch_id="epoch-requested-secret")
    error_type = _epoch_conflict_error_type()

    with pytest.raises(error_type):
        mismatched.append(event, idempotency_key="delivery-stable-secret")


def test_concurrent_first_appends_choose_exactly_one_active_epoch(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    candidates = (
        ledger_factory(database, epoch_id="epoch-one"),
        ledger_factory(database, epoch_id="epoch-two"),
    )
    barrier = Barrier(2)

    def append_candidate(index: int) -> StoredEvent | Exception:
        barrier.wait()
        try:
            return candidates[index].append(
                make_event(f"evt-{index}"),
                idempotency_key=f"delivery-{index}",
            )
        except Exception as error:  # returned for exact public outcome assertions
            return error

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(append_candidate, range(2)))

    error_type = getattr(public_api, "EpochConflictError", None)
    assert isinstance(error_type, type), "EpochConflictError must be publicly exported"
    stored = [outcome for outcome in outcomes if isinstance(outcome, StoredEvent)]
    conflicts = [outcome for outcome in outcomes if isinstance(outcome, error_type)]
    assert len(stored) == 1
    assert len(conflicts) == 1
    assert stored[0].position == 1
    assert stored[0].previous_hash == "0" * 64


def test_concurrent_constructors_can_initialize_one_fresh_database(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = tmp_path / "ledger.sqlite3"
    worker_count = 8
    journal_barrier = Barrier(worker_count)
    real_connect = sqlite_ledger_module.sqlite3.connect

    class SynchronizedConnection:
        def __init__(self, connection: sqlite3.Connection) -> None:
            self._connection = connection
            self._synchronized = False

        @property
        def row_factory(self) -> Any:
            return self._connection.row_factory

        @row_factory.setter
        def row_factory(self, value: Any) -> None:
            self._connection.row_factory = value

        def execute(
            self,
            sql: str,
            parameters: tuple[object, ...] = (),
        ) -> sqlite3.Cursor:
            if sql == "PRAGMA journal_mode = WAL" and not self._synchronized:
                self._synchronized = True
                journal_barrier.wait()
                busy = sqlite3.OperationalError("database is locked")
                busy.sqlite_errorcode = sqlite3.SQLITE_BUSY
                raise busy
            return self._connection.execute(sql, parameters)

        def __getattr__(self, name: str) -> Any:
            return getattr(self._connection, name)

    def synchronized_connect(*args: Any, **kwargs: Any) -> SynchronizedConnection:
        return SynchronizedConnection(real_connect(*args, **kwargs))

    monkeypatch.setattr(sqlite_ledger_module.sqlite3, "connect", synchronized_connect)

    def initialize(_: int) -> None:
        with SQLiteEventLedger(database) as ledger:
            assert ledger.verify(namespace=f"namespace-{_}") is True

    with ThreadPoolExecutor(max_workers=worker_count) as pool:
        list(pool.map(initialize, range(worker_count)))


@pytest.mark.parametrize("error_code", [None, sqlite3.SQLITE_ERROR])
def test_bootstrap_retry_rejects_non_lock_operational_errors(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
    error_code: int | None,
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")
    error = sqlite3.OperationalError("non-lock bootstrap failure")
    if error_code is not None:
        error.sqlite_errorcode = error_code
    failing_connection = _AlwaysFailingBootstrapConnection(error)
    original_connection = ledger._connection
    ledger._connection = failing_connection
    try:
        with pytest.raises(sqlite3.OperationalError) as raised:
            ledger._execute_bootstrap_with_retry("PRAGMA journal_mode = WAL")
    finally:
        ledger._connection = original_connection

    assert raised.value is error
    assert failing_connection.attempts == 1


def test_bootstrap_retry_caps_native_wait_to_its_overall_deadline(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")
    error = sqlite3.OperationalError("database is locked")
    error.sqlite_errorcode = sqlite3.SQLITE_BUSY
    clock = [0.0]
    failing_connection = _BlockingBootstrapConnection(error, clock)
    original_connection = ledger._connection
    ledger._connection = failing_connection
    monkeypatch.setattr(sqlite_ledger_module, "_SQLITE_BUSY_TIMEOUT_SECONDS", 0.03)
    monkeypatch.setattr(sqlite_ledger_module.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        sqlite_ledger_module.time,
        "sleep",
        lambda seconds: clock.__setitem__(0, clock[0] + seconds),
    )
    try:
        with pytest.raises(sqlite3.OperationalError) as raised:
            ledger._execute_bootstrap_with_retry("PRAGMA journal_mode = WAL")
    finally:
        ledger._connection = original_connection

    assert raised.value is error
    assert failing_connection.attempts >= 2
    assert clock[0] <= 0.031
    assert failing_connection.busy_timeouts[-1] == 0
    assert max(failing_connection.busy_timeouts) <= 30


@pytest.mark.parametrize("path_kind", ["missing_parent", "directory"])
def test_connect_path_failures_are_wrapped_and_redacted(tmp_path: Path, path_kind: str) -> None:
    if path_kind == "missing_parent":
        database = tmp_path / "customer-secret-parent" / "customer-secret-ledger.sqlite3"
    else:
        database = tmp_path / "customer-secret-directory"
        database.mkdir()

    with pytest.raises(LedgerUnavailableError) as raised:
        SQLiteEventLedger(database)

    _assert_unavailable_diagnostics(raised.value, database, operation="initialize")


def test_permission_like_connect_failure_is_wrapped_and_redacted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "customer-secret-ledger.sqlite3"

    def reject_connect(*_: object, **__: object) -> sqlite3.Connection:
        raise sqlite3.OperationalError(f"permission denied for {database}")

    monkeypatch.setattr(sqlite_ledger_module.sqlite3, "connect", reject_connect)

    with pytest.raises(LedgerUnavailableError) as raised:
        SQLiteEventLedger(database)

    _assert_unavailable_diagnostics(raised.value, database, operation="initialize")


def test_embedded_nul_connect_failure_is_wrapped_and_redacted() -> None:
    database = "customer-secret\0ledger.sqlite3"

    with pytest.raises(LedgerUnavailableError) as raised:
        SQLiteEventLedger(database)

    error = raised.value
    assert error.code == "LEDGER_UNAVAILABLE"
    assert error.operation == "initialize"
    assert error.path == database
    _assert_redacted(error, database, "customer-secret", "ledger.sqlite3")


def test_sqlite_older_than_3_37_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "customer-secret-ledger.sqlite3"
    monkeypatch.setattr(sqlite_ledger_module.sqlite3, "sqlite_version_info", (3, 36, 99))

    with pytest.raises(LedgerUnavailableError) as raised:
        SQLiteEventLedger(database)

    _assert_unavailable_diagnostics(raised.value, database, operation="initialize")


def test_sqlite_3_37_is_accepted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sqlite_ledger_module.sqlite3, "sqlite_version_info", (3, 37, 0))

    with SQLiteEventLedger(tmp_path / "ledger.sqlite3") as ledger:
        stored = ledger.append(make_event("evt-0001"), idempotency_key="delivery-0001")

    assert stored.position == 1


def test_ledger_identifiers_accept_the_exact_limit(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    exact = "x" * MAX_IDENTIFIER_LENGTH
    ledger = ledger_factory(tmp_path / "ledger.sqlite3", epoch_id=exact)
    event = make_event(exact, namespace=exact)

    stored = ledger.append(event, idempotency_key=exact)

    assert ledger.get(namespace=exact, event_id=exact) == stored


@pytest.mark.parametrize("operation", ["epoch", "idempotency", "get_namespace", "get_event"])
def test_ledger_identifiers_over_the_limit_are_rejected(
    tmp_path: Path,
    operation: str,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    over_limit = "x" * (MAX_IDENTIFIER_LENGTH + 1)
    database = tmp_path / "ledger.sqlite3"

    with pytest.raises(ValueError):
        if operation == "epoch":
            SQLiteEventLedger(database, epoch_id=over_limit)
        else:
            ledger = ledger_factory(database)
            if operation == "idempotency":
                ledger.append(make_event("evt-0001"), idempotency_key=over_limit)
            elif operation == "get_namespace":
                ledger.get(namespace=over_limit, event_id="evt-0001")
            else:
                ledger.get(namespace=NAMESPACE_A, event_id=over_limit)


def test_persisted_overdeep_json_is_a_canonical_integrity_failure(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledger = ledger_factory(database)
    event = make_event("evt-overdeep-secret")
    ledger.append(event, idempotency_key="delivery-overdeep-secret")
    canonical = canonical_serialize(event)
    payload: dict[str, Any] = json.loads(canonical[len(DOMAIN_SEPARATOR) :])
    payload["content"] = _nested_list(MAX_JSON_DEPTH + 1)
    corrupted = DOMAIN_SEPARATOR + json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    _execute(
        database,
        "UPDATE ledger_events SET canonical_bytes = ? WHERE event_id = ?",
        (corrupted, event.id),
    )

    with pytest.raises(LedgerIntegrityError) as raised:
        ledger.verify(namespace=NAMESPACE_A)

    assert raised.value.reason is IntegrityReason.CANONICAL_BYTES_MISMATCH


def test_persisted_oversized_event_is_a_canonical_integrity_failure(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledger = ledger_factory(database)
    event = make_event("evt-oversized-secret")
    ledger.append(event, idempotency_key="delivery-oversized-secret")
    oversized = DOMAIN_SEPARATOR + b"x" * public_api.MAX_CANONICAL_EVENT_BYTES
    _execute(
        database,
        "UPDATE ledger_events SET canonical_bytes = ? WHERE event_id = ?",
        (oversized, event.id),
    )

    with pytest.raises(LedgerIntegrityError) as raised:
        ledger.verify(namespace=NAMESPACE_A)

    assert raised.value.reason is IntegrityReason.CANONICAL_BYTES_MISMATCH


def test_legacy_parallel_epochs_without_an_active_pointer_fail_integrity(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledger = ledger_factory(database, epoch_id="epoch-one")
    ledger.append(make_event("evt-legacy-secret"), idempotency_key="delivery-legacy-secret")
    _execute(database, "DELETE FROM active_epochs WHERE namespace = ?", (NAMESPACE_A,))
    _execute(
        database,
        """
        INSERT INTO ledger_heads (namespace, epoch_id, position, event_hash)
        VALUES (?, ?, ?, ?)
        """,
        (NAMESPACE_A, "epoch-two", 1, "f" * 64),
    )

    with pytest.raises(LedgerIntegrityError) as raised:
        ledger.verify(namespace=NAMESPACE_A)

    assert raised.value.reason is IntegrityReason.SCOPE_MISMATCH


@pytest.mark.parametrize("operation", ["verify", "append"])
def test_missing_active_pointer_for_an_existing_chain_fails_integrity(
    tmp_path: Path,
    operation: str,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledger = ledger_factory(database)
    ledger.append(make_event("evt-existing"), idempotency_key="delivery-existing")
    _execute(database, "DELETE FROM active_epochs WHERE namespace = ?", (NAMESPACE_A,))

    with pytest.raises(LedgerIntegrityError) as raised:
        if operation == "verify":
            ledger.verify(namespace=NAMESPACE_A)
        else:
            ledger.append(make_event("evt-next"), idempotency_key="delivery-next")

    assert raised.value.reason is IntegrityReason.SCOPE_MISMATCH
    assert ledger._connection.execute("SELECT COUNT(*) FROM active_epochs").fetchone()[0] == 0
    assert ledger._connection.execute("SELECT COUNT(*) FROM ledger_events").fetchone()[0] == 1
    assert ledger._connection.execute("SELECT COUNT(*) FROM ledger_heads").fetchone()[0] == 1


@pytest.mark.parametrize("operation", ["verify", "append"])
def test_active_pointer_without_chain_rows_fails_integrity(
    tmp_path: Path,
    operation: str,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledger = ledger_factory(database)
    ledger.append(make_event("evt-deleted"), idempotency_key="delivery-deleted")
    _execute(database, "DELETE FROM ledger_events WHERE namespace = ?", (NAMESPACE_A,))
    _execute(database, "DELETE FROM ledger_heads WHERE namespace = ?", (NAMESPACE_A,))

    with pytest.raises(LedgerIntegrityError) as raised:
        if operation == "verify":
            ledger.verify(namespace=NAMESPACE_A)
        else:
            ledger.append(make_event("evt-reset"), idempotency_key="delivery-reset")

    assert raised.value.reason is IntegrityReason.HEAD_MISMATCH
    assert ledger._connection.execute("SELECT COUNT(*) FROM active_epochs").fetchone()[0] == 1
    assert ledger._connection.execute("SELECT COUNT(*) FROM ledger_events").fetchone()[0] == 0
    assert ledger._connection.execute("SELECT COUNT(*) FROM ledger_heads").fetchone()[0] == 0


def test_idempotency_conflict_error_has_structured_but_not_public_raw_values(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")
    key = "idempotency-private-secret"
    ledger.append(make_event("evt-original-secret"), idempotency_key=key)

    with pytest.raises(IdempotencyConflictError) as raised:
        ledger.append(make_event("evt-conflict-secret"), idempotency_key=key)

    error = raised.value
    assert error.code == "IDEMPOTENCY_CONFLICT"
    assert error.namespace == NAMESPACE_A
    assert error.idempotency_key == key
    _assert_redacted(error, NAMESPACE_A, key, "evt-original-secret", "evt-conflict-secret")


def test_duplicate_event_error_has_structured_but_not_public_raw_values(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    epoch_id = "epoch-private-secret"
    event_id = "evt-duplicate-secret"
    ledger = ledger_factory(tmp_path / "ledger.sqlite3", epoch_id=epoch_id)
    ledger.append(make_event(event_id), idempotency_key="delivery-one-secret")

    with pytest.raises(DuplicateEventError) as raised:
        ledger.append(
            make_event(event_id, content="different"),
            idempotency_key="delivery-two-secret",
        )

    error = raised.value
    assert error.code == "DUPLICATE_EVENT"
    assert error.namespace == NAMESPACE_A
    assert error.epoch_id == epoch_id
    assert error.event_id == event_id
    _assert_redacted(error, NAMESPACE_A, epoch_id, event_id, "delivery-two-secret")


def test_integrity_error_has_structured_but_not_public_raw_values(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    database = tmp_path / "ledger.sqlite3"
    epoch_id = "epoch-private-secret"
    event_id = "evt-integrity-secret"
    ledger = ledger_factory(database, epoch_id=epoch_id)
    ledger.append(make_event(event_id), idempotency_key="delivery-integrity-secret")
    _execute(
        database,
        "UPDATE ledger_events SET event_hash = ? WHERE event_id = ?",
        ("f" * 64, event_id),
    )

    with pytest.raises(LedgerIntegrityError) as raised:
        ledger.verify(namespace=NAMESPACE_A)

    error = raised.value
    assert error.code == "LEDGER_INTEGRITY"
    assert error.location.namespace == NAMESPACE_A
    assert error.location.epoch_id == epoch_id
    assert error.location.event_id == event_id
    _assert_redacted(error, NAMESPACE_A, epoch_id, event_id)


def test_not_found_error_has_stable_code_and_redacted_public_string(
    tmp_path: Path,
    ledger_factory: Callable[..., SQLiteEventLedger],
) -> None:
    event_id = "evt-not-found-secret"
    ledger = ledger_factory(tmp_path / "ledger.sqlite3")

    with pytest.raises(EventNotFoundError) as raised:
        ledger.get(namespace=NAMESPACE_A, event_id=event_id)

    assert raised.value.code == "EVENT_NOT_FOUND"
    _assert_redacted(raised.value, NAMESPACE_A, event_id)


def _epoch_conflict_error_type() -> type[Exception]:
    error_type = getattr(public_api, "EpochConflictError", None)
    assert isinstance(error_type, type), "EpochConflictError must be publicly exported"
    assert issubclass(error_type, Exception)
    return error_type


def _assert_epoch_conflict_diagnostics(error: Exception) -> None:
    assert error.code == "EPOCH_CONFLICT"
    assert error.namespace == NAMESPACE_A
    assert error.active_epoch_id == "epoch-active-secret"
    assert error.requested_epoch_id == "epoch-requested-secret"
    _assert_redacted(
        error,
        NAMESPACE_A,
        "epoch-active-secret",
        "epoch-requested-secret",
    )


def _assert_unavailable_diagnostics(
    error: LedgerUnavailableError,
    database: Path,
    *,
    operation: str,
) -> None:
    assert error.code == "LEDGER_UNAVAILABLE"
    assert error.operation == operation
    assert error.path == str(database)
    _assert_redacted(error, str(database), database.name, "customer-secret")


def _assert_redacted(error: Exception, *raw_values: str) -> None:
    public_message = str(error)
    assert public_message
    for raw_value in raw_values:
        assert raw_value not in public_message


def _nested_list(depth: int) -> object:
    value: object = "leaf"
    for _ in range(depth):
        value = [value]
    return value


class _AlwaysFailingBootstrapConnection:
    def __init__(self, error: sqlite3.OperationalError) -> None:
        self._error = error
        self.attempts = 0

    def execute(self, sql: str) -> Any:
        if sql.startswith("PRAGMA busy_timeout = "):
            return None
        self.attempts += 1
        raise self._error


class _BlockingBootstrapConnection:
    def __init__(self, error: sqlite3.OperationalError, clock: list[float]) -> None:
        self._error = error
        self._clock = clock
        self._busy_timeout_ms = 30_000
        self.busy_timeouts: list[int] = []
        self.attempts = 0

    def execute(self, sql: str) -> Any:
        if sql.startswith("PRAGMA busy_timeout = "):
            self._busy_timeout_ms = int(sql.rsplit(" ", 1)[-1])
            self.busy_timeouts.append(self._busy_timeout_ms)
            return None
        self.attempts += 1
        if self.attempts == 1:
            self._clock[0] += 0.025
        else:
            self._clock[0] += self._busy_timeout_ms / 1000
        raise self._error


def _execute(database: Path, sql: str, parameters: tuple[object, ...] = ()) -> None:
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(sql, parameters)
