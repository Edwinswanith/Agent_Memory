from __future__ import annotations

from datetime import UTC, datetime

import pytest

from agent_context_engine import (
    MAX_CANONICAL_EVENT_BYTES,
    EventEnvelope,
    EventValidationError,
    SourceType,
)
from agent_context_engine.codec import events as codec_events
from agent_context_engine.domain import events as domain_events

BASE_TIME = datetime(2026, 8, 24, 4, 30, tzinfo=UTC)


def make_event(**overrides: object) -> EventEnvelope:
    values: dict[str, object] = {
        "schema_version": "1",
        "id": "evt-0001",
        "namespace": "org:acme/project:scalar-limit",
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


@pytest.mark.parametrize(
    "location",
    ["content", "content_value", "content_key", "metadata_value", "metadata_key"],
)
def test_post_nfc_string_exactly_at_the_scalar_byte_limit_is_accepted(
    location: str,
) -> None:
    exact = "e\u0301" * (MAX_CANONICAL_EVENT_BYTES // 2)

    event = _event_with_string(location, exact)

    assert event


@pytest.mark.parametrize(
    "location",
    ["content", "content_value", "content_key", "metadata_value", "metadata_key"],
)
def test_post_nfc_string_over_scalar_byte_limit_fails_before_serialization(
    location: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    oversized = "e\u0301" * (MAX_CANONICAL_EVENT_BYTES // 2) + "x"

    def serialization_must_not_run(*_: object, **__: object) -> str:
        raise AssertionError("json.dumps must not run for an oversized scalar")

    monkeypatch.setattr(codec_events.json, "dumps", serialization_must_not_run)

    with pytest.raises(EventValidationError):
        _event_with_string(location, oversized)


def test_impossible_raw_scalar_length_fails_before_nfc_normalization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    impossible = "x" * (MAX_CANONICAL_EVENT_BYTES * 4 + 1)
    original_normalize = domain_events.unicodedata.normalize

    def reject_oversized_normalization(form: str, value: str) -> str:
        if len(value) > MAX_CANONICAL_EVENT_BYTES * 4:
            raise AssertionError("NFC normalization must not run for an impossible scalar")
        return original_normalize(form, value)

    monkeypatch.setattr(domain_events.unicodedata, "normalize", reject_oversized_normalization)

    with pytest.raises(EventValidationError):
        make_event(content=impossible)


def _event_with_string(location: str, value: str) -> EventEnvelope:
    if location == "content":
        return make_event(content=value)
    if location == "content_value":
        return make_event(content={"": value})
    if location == "content_key":
        return make_event(content={value: None})
    if location == "metadata_value":
        return make_event(metadata={"": value})
    return make_event(metadata={value: None})
