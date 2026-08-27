from __future__ import annotations

from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path

import pytest

from agent_context_engine import (
    EventEnvelope,
    LedgerUnavailableError,
    PostgresCanaryKillSwitch,
    PostgresEventLedger,
    SourceType,
)
from agent_context_engine.operations import canary as canary_module

UNUSED_DSN = "postgresql://unused.invalid/agent_context"


def _event() -> EventEnvelope:
    timestamp = datetime(2026, 8, 27, tzinfo=UTC)
    return EventEnvelope(
        schema_version="1",
        id="postgres-contract-event",
        namespace="contract:tenant-a",
        event_type="observation",
        actor_id="contract-test",
        content={"status": "ready"},
        source_type=SourceType.TOOL,
        event_time=timestamp,
        transaction_time=timestamp,
        metadata={},
    )


def test_postgres_ledger_validates_without_opening_a_connection() -> None:
    with pytest.raises(ValueError, match="DSN"):
        PostgresEventLedger("")
    with pytest.raises(TypeError, match="initialize_schema"):
        PostgresEventLedger(UNUSED_DSN, initialize_schema=object())  # type: ignore[arg-type]

    ledger = PostgresEventLedger(UNUSED_DSN, initialize_schema=False)
    assert ledger.epoch_id == "epoch-1"
    with pytest.raises(TypeError, match="event"):
        ledger.append(object(), idempotency_key="operation")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="after_position"):
        ledger.replay_from(
            namespace="contract:tenant-a",
            after_position=True,
            previous_hash="0" * 64,
        )
    with pytest.raises(ValueError, match="negative"):
        ledger.replay_from(
            namespace="contract:tenant-a",
            after_position=-1,
            previous_hash="0" * 64,
        )
    with pytest.raises(ValueError, match="SHA-256"):
        ledger.replay_from(
            namespace="contract:tenant-a",
            after_position=0,
            previous_hash="invalid",
        )
    with pytest.raises(ValueError, match="SHA-256"):
        ledger.replay_from(
            namespace="contract:tenant-a",
            after_position=0,
            previous_hash="z" * 64,
        )

    ledger.close()
    ledger.close()
    with pytest.raises(LedgerUnavailableError):
        ledger.replay(namespace=_event().namespace)


def test_postgres_canary_supports_migration_owned_schema_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    statements: list[str] = []

    class Cursor:
        def __enter__(self) -> Cursor:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def execute(self, statement: str, parameters: object = None) -> None:
            del parameters
            statements.append(statement)

    class Connection:
        def __enter__(self) -> Connection:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def cursor(self) -> Cursor:
            return Cursor()

    class Driver:
        def connect(self, *_: object, **__: object) -> Connection:
            return Connection()

    monkeypatch.setattr(canary_module.importlib, "import_module", lambda _: Driver())
    switch = PostgresCanaryKillSwitch(
        UNUSED_DSN,
        scope="contract-release",
        initialize_schema=False,
    )
    assert isinstance(switch, PostgresCanaryKillSwitch)
    assert len(statements) == 1
    assert "INSERT INTO agent_context_canary_kill_switch" in statements[0]
    with pytest.raises(TypeError, match="initialize_schema"):
        PostgresCanaryKillSwitch(
            UNUSED_DSN,
            scope="contract-release",
            initialize_schema=object(),  # type: ignore[arg-type]
        )


def test_packaged_postgres_migration_matches_operator_copy() -> None:
    repository_root = Path(__file__).resolve().parents[2]
    operator_copy = repository_root / "migrations" / "postgres" / "0001_agent_context.sql"
    packaged = files("agent_context_engine.store").joinpath("migrations/0001_agent_context.sql")

    assert packaged.read_bytes() == operator_copy.read_bytes()
