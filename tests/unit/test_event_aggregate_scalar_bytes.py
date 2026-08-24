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

BASE_TIME = datetime(2026, 8, 24, 4, 30, tzinfo=UTC)


def make_event(*, content: object, metadata: object) -> EventEnvelope:
    return EventEnvelope(
        schema_version="1",
        id="evt-aggregate-scalar-limit",
        namespace="org:acme/project:scalar-limit",
        event_type="observation",
        actor_id="deployment-health-check",
        content=content,
        source_type=SourceType.TOOL,
        event_time=BASE_TIME,
        transaction_time=BASE_TIME,
        metadata=metadata,
    )


def test_aggregate_post_nfc_scalar_bytes_at_the_limit_are_accepted() -> None:
    half = "x" * (MAX_CANONICAL_EVENT_BYTES // 2)

    event = make_event(content=[half], metadata={"": half})

    assert event


@pytest.mark.parametrize("location", ["values", "keys"])
def test_aggregate_post_nfc_scalar_bytes_over_the_limit_are_rejected(
    location: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    half = "x" * (MAX_CANONICAL_EVENT_BYTES // 2)
    over_half = half + "x"

    def serialization_must_not_run(*_: object, **__: object) -> str:
        raise AssertionError("json.dumps must not run for an oversized scalar aggregate")

    monkeypatch.setattr(codec_events.json, "dumps", serialization_must_not_run)

    with pytest.raises(EventValidationError):
        if location == "values":
            make_event(content=[half], metadata={"": over_half})
        else:
            make_event(content={half: None}, metadata={over_half: None})
