from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import pytest

import agent_context_engine as public_api
from agent_context_engine import (
    EventEnvelope,
    EventValidationError,
    SourceType,
    canonical_serialize,
)

EXPECTED_MAX_IDENTIFIER_LENGTH = 512
EXPECTED_MAX_JSON_DEPTH = 32
EXPECTED_MAX_COLLECTION_MEMBERS = 10_000
EXPECTED_MAX_CANONICAL_EVENT_BYTES = 1_048_576
BASE_TIME = datetime(2026, 8, 24, 4, 30, tzinfo=UTC)


def make_event(**overrides: object) -> EventEnvelope:
    values: dict[str, object] = {
        "schema_version": "1",
        "id": "evt-0001",
        "namespace": "org:acme/project:alpha",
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


def test_resource_limit_constants_are_part_of_the_public_contract() -> None:
    assert public_api.MAX_IDENTIFIER_LENGTH == EXPECTED_MAX_IDENTIFIER_LENGTH
    assert public_api.MAX_JSON_DEPTH == EXPECTED_MAX_JSON_DEPTH
    assert public_api.MAX_COLLECTION_MEMBERS == EXPECTED_MAX_COLLECTION_MEMBERS
    assert public_api.MAX_CANONICAL_EVENT_BYTES == EXPECTED_MAX_CANONICAL_EVENT_BYTES


@pytest.mark.parametrize("field", ["id", "namespace", "event_type", "actor_id"])
def test_event_identifier_at_the_post_nfc_limit_is_accepted(field: str) -> None:
    value = "x" * EXPECTED_MAX_IDENTIFIER_LENGTH

    event = make_event(**{field: value})

    assert getattr(event, field) == value


@pytest.mark.parametrize("field", ["id", "namespace", "event_type", "actor_id"])
def test_event_identifier_over_the_post_nfc_limit_is_rejected(field: str) -> None:
    value = "x" * (EXPECTED_MAX_IDENTIFIER_LENGTH + 1)

    with pytest.raises(EventValidationError, match=field):
        make_event(**{field: value})


def test_identifier_limit_counts_code_points_after_nfc_normalization() -> None:
    decomposed = "e\u0301" * EXPECTED_MAX_IDENTIFIER_LENGTH

    event = make_event(id=decomposed)

    assert event.id == "\u00e9" * EXPECTED_MAX_IDENTIFIER_LENGTH


@pytest.mark.parametrize(
    "field",
    ["content", "metadata"],
)
def test_json_container_at_the_maximum_depth_is_accepted(field: str) -> None:
    value = _nested_mapping(EXPECTED_MAX_JSON_DEPTH)

    event = make_event(**{field: value})

    assert event


@pytest.mark.parametrize(
    "field",
    ["content", "metadata"],
)
def test_json_container_over_the_maximum_depth_is_rejected(field: str) -> None:
    value = _nested_mapping(EXPECTED_MAX_JSON_DEPTH + 1)

    with pytest.raises(EventValidationError):
        make_event(**{field: value})


def test_aggregate_collection_member_limit_counts_content_and_metadata() -> None:
    content_members = EXPECTED_MAX_COLLECTION_MEMBERS // 2
    metadata_members = EXPECTED_MAX_COLLECTION_MEMBERS - content_members - 1

    event = make_event(
        content=[None] * content_members,
        metadata={"items": [None] * metadata_members},
    )

    assert event


def test_aggregate_collection_member_limit_rejects_one_extra_nested_member() -> None:
    content_members = EXPECTED_MAX_COLLECTION_MEMBERS // 2
    metadata_members = EXPECTED_MAX_COLLECTION_MEMBERS - content_members

    with pytest.raises(EventValidationError):
        make_event(
            content=[None] * content_members,
            metadata={"items": [None] * metadata_members},
        )


@pytest.mark.parametrize("cycle_factory", [lambda: [], lambda: {}])
def test_cyclic_json_is_rejected_as_validation_error_not_recursion_error(
    cycle_factory: Callable[[], list[object] | dict[str, object]],
) -> None:
    cyclic = cycle_factory()
    if isinstance(cyclic, list):
        cyclic.append(cyclic)
    else:
        cyclic["self"] = cyclic

    with pytest.raises(EventValidationError):
        make_event(content=cyclic)


def test_canonical_payload_exactly_at_the_byte_limit_is_accepted() -> None:
    empty_content_event = make_event(content="")
    empty_size = len(canonical_serialize(empty_content_event))
    content = "x" * (EXPECTED_MAX_CANONICAL_EVENT_BYTES - empty_size)

    encoded = canonical_serialize(make_event(content=content))

    assert len(encoded) == EXPECTED_MAX_CANONICAL_EVENT_BYTES


def test_canonical_payload_over_the_byte_limit_is_rejected() -> None:
    empty_size = len(canonical_serialize(make_event(content="")))
    content = "x" * (EXPECTED_MAX_CANONICAL_EVENT_BYTES - empty_size + 1)

    with pytest.raises(EventValidationError):
        canonical_serialize(make_event(content=content))


def _nested_mapping(depth: int) -> object:
    value: object = "leaf"
    for _ in range(depth):
        value = {"child": value}
    return value
