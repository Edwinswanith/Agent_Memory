from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from agent_context_engine import (
    MAX_IDENTIFIER_LENGTH,
    EventEnvelope,
    EventValidationError,
    SourceType,
    SQLiteEventLedger,
)
from agent_context_engine.domain import events as domain_events

BASE_TIME = datetime(2026, 8, 24, 4, 30, tzinfo=UTC)
OVERSIZED_RAW_IDENTIFIER = "x" * (MAX_IDENTIFIER_LENGTH * 4 + 1)


def make_event(**overrides: object) -> EventEnvelope:
    values: dict[str, object] = {
        "schema_version": "1",
        "id": "evt-0001",
        "namespace": "org:acme/project:identifier-limit",
        "event_type": "observation",
        "actor_id": "deployment-health-check",
        "content": None,
        "source_type": SourceType.TOOL,
        "event_time": BASE_TIME,
        "transaction_time": BASE_TIME,
        "metadata": {},
    }
    values.update(overrides)
    return EventEnvelope(**values)


@pytest.mark.parametrize("field", ["id", "namespace", "event_type", "actor_id"])
def test_event_identifier_with_impossible_raw_length_fails_before_normalization(
    field: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _forbid_normalization(monkeypatch)

    with pytest.raises(EventValidationError, match=field):
        make_event(**{field: OVERSIZED_RAW_IDENTIFIER})


def test_unsupported_schema_fails_before_nfc_normalization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    oversized_schema = "1" * (MAX_IDENTIFIER_LENGTH * 4 + 1)
    original_normalize = domain_events.unicodedata.normalize

    def reject_schema_normalization(form: str, value: str) -> str:
        if value is oversized_schema:
            raise AssertionError("unsupported schema must not be normalized")
        return original_normalize(form, value)

    monkeypatch.setattr(domain_events.unicodedata, "normalize", reject_schema_normalization)

    with pytest.raises(EventValidationError, match="schema_version"):
        make_event(schema_version=oversized_schema)


@pytest.mark.parametrize("operation", ["epoch", "idempotency", "namespace", "event_id"])
def test_ledger_identifier_with_impossible_raw_length_fails_before_normalization(
    tmp_path: Path,
    operation: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = tmp_path / "ledger.sqlite3"
    ledger = None if operation == "epoch" else SQLiteEventLedger(database)
    event = make_event()
    _forbid_normalization(monkeypatch)

    with pytest.raises(ValueError):
        if operation == "epoch":
            SQLiteEventLedger(database, epoch_id=OVERSIZED_RAW_IDENTIFIER)
        elif operation == "idempotency":
            assert ledger is not None
            ledger.append(event, idempotency_key=OVERSIZED_RAW_IDENTIFIER)
        elif operation == "namespace":
            assert ledger is not None
            ledger.get(namespace=OVERSIZED_RAW_IDENTIFIER, event_id="evt-0001")
        else:
            assert ledger is not None
            ledger.get(
                namespace="org:acme/project:identifier-limit",
                event_id=OVERSIZED_RAW_IDENTIFIER,
            )

    if ledger is not None:
        ledger.close()


def _forbid_normalization(monkeypatch: pytest.MonkeyPatch) -> None:
    original_normalize = domain_events.unicodedata.normalize

    def normalization_must_not_run(form: str, value: str) -> str:
        if len(value) > MAX_IDENTIFIER_LENGTH * 4:
            raise AssertionError("NFC normalization must not run for an impossible identifier")
        return original_normalize(form, value)

    monkeypatch.setattr(domain_events.unicodedata, "normalize", normalization_must_not_run)
