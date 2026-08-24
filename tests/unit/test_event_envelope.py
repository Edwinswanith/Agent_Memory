from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta, timezone

import pytest

from agent_context_engine import (
    GENESIS_HASH,
    EventEnvelope,
    EventValidationError,
    SourceType,
    StoredEvent,
    canonical_serialize,
    compute_event_hash,
)

BASE_TIME = datetime(2026, 8, 22, 4, 30, tzinfo=UTC)


class PlatformDependentDatetime(datetime):
    def strftime(self, format: str) -> str:
        return f"platform-dependent:{format}"


def make_event(**overrides: object) -> EventEnvelope:
    values: dict[str, object] = {
        "schema_version": "1",
        "id": "evt-0001",
        "namespace": "org:acme/project:alpha",
        "event_type": "user_message",
        "actor_id": "user:42",
        "content": "Continue the deployment diagnosis.",
        "source_type": SourceType.USER,
        "event_time": BASE_TIME,
        "transaction_time": BASE_TIME + timedelta(seconds=1),
        "metadata": {"request_id": "req-0001"},
    }
    values.update(overrides)
    return EventEnvelope(**values)


def test_event_envelope_accepts_and_normalizes_all_canonical_fields() -> None:
    india = timezone(timedelta(hours=5, minutes=30))

    event = make_event(
        event_time=datetime(2026, 8, 22, 10, 0, tzinfo=india),
        transaction_time=datetime(2026, 8, 22, 10, 0, 1, tzinfo=india),
    )

    assert event.schema_version == "1"
    assert event.id == "evt-0001"
    assert event.namespace == "org:acme/project:alpha"
    assert event.event_type == "user_message"
    assert event.actor_id == "user:42"
    assert event.content == "Continue the deployment diagnosis."
    assert event.source_type is SourceType.USER
    assert event.event_time == BASE_TIME
    assert event.event_time.utcoffset() == timedelta(0)
    assert event.transaction_time == BASE_TIME + timedelta(seconds=1)
    assert event.transaction_time.utcoffset() == timedelta(0)
    assert event.metadata == {"request_id": "req-0001"}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("schema_version", True),
        ("schema_version", 1),
        ("schema_version", 0),
        ("schema_version", ""),
        ("schema_version", "2"),
        ("id", " "),
        ("namespace", ""),
        ("event_type", "\t"),
        ("actor_id", None),
        ("source_type", "USER"),
        ("metadata", []),
        ("metadata", {1: "non-string map key"}),
        ("metadata", {"unsupported": object()}),
        ("content", 1.5),
        ("content", float("inf")),
        ("content", float("-inf")),
        ("content", float("nan")),
        ("content", 2**53),
        ("content", -(2**53)),
        ("content", b"bytes are not JSON"),
        ("content", ("tuples", "are", "not", "lists")),
        ("content", {1: "non-string map key"}),
        ("content", {"caf\u00e9": 1, "cafe\u0301": 2}),
        ("content", "\ud800"),
        ("event_time", "2026-08-22T04:30:00Z"),
        ("transaction_time", None),
    ],
)
def test_event_envelope_rejects_invalid_or_unresolved_fields(field: str, value: object) -> None:
    with pytest.raises((TypeError, ValueError), match=field):
        make_event(**{field: value})


@pytest.mark.parametrize("field", ["event_time", "transaction_time"])
def test_event_envelope_rejects_naive_timestamps(field: str) -> None:
    naive = datetime(2026, 8, 22, 4, 30)

    with pytest.raises((TypeError, ValueError), match=field):
        make_event(**{field: naive})


@pytest.mark.parametrize("field", ["event_time", "transaction_time"])
@pytest.mark.parametrize(
    "value",
    [
        datetime.min.replace(tzinfo=timezone(timedelta(hours=1))),
        datetime.max.replace(tzinfo=timezone(timedelta(hours=-1))),
    ],
)
def test_event_envelope_rejects_timestamps_outside_the_utc_range(
    field: str,
    value: datetime,
) -> None:
    with pytest.raises(
        EventValidationError, match=rf"^{field} is outside the supported UTC range$"
    ):
        make_event(**{field: value})


def test_event_envelope_is_immutable() -> None:
    event = make_event()

    with pytest.raises(AttributeError):
        event.content = "silently rewritten"


def test_event_envelope_defensively_copies_nested_canonical_values() -> None:
    content = {"steps": ["before"]}
    metadata = {"labels": ["trusted"]}
    event = make_event(content=content, metadata=metadata)
    encoded_before_external_mutation = canonical_serialize(event)

    content["steps"].append("after")
    metadata["labels"].append("changed")

    assert canonical_serialize(event) == encoded_before_external_mutation


@pytest.mark.parametrize(
    "content",
    [
        None,
        True,
        False,
        "Unicode is valid: \u03c0 \U0001f680",
        -(2**53 - 1),
        2**53 - 1,
        [None, True, "nested", 42],
        {"nested": {"list": [1, 2, 3]}},
    ],
)
def test_event_envelope_accepts_the_v1_safe_json_value_domain(content: object) -> None:
    event = make_event(content=content)

    assert canonical_serialize(event)


def test_canonical_serialization_normalizes_all_scalar_envelope_strings() -> None:
    decomposed = make_event(
        id="evt-cafe\u0301",
        namespace="org:acme/project:cafe\u0301",
        event_type="message-cafe\u0301",
        actor_id="user:cafe\u0301",
    )
    composed = make_event(
        id="evt-caf\u00e9",
        namespace="org:acme/project:caf\u00e9",
        event_type="message-caf\u00e9",
        actor_id="user:caf\u00e9",
    )

    assert canonical_serialize(decomposed) == canonical_serialize(composed)


def test_canonical_serialization_has_a_stable_golden_encoding() -> None:
    india = timezone(timedelta(hours=5, minutes=30))
    decomposed_cafe = "cafe\u0301"
    event = make_event(
        id="evt-canonical",
        content=decomposed_cafe,
        event_time=datetime(2026, 8, 22, 10, 0, 0, 123456, tzinfo=india),
        transaction_time=datetime(2026, 8, 22, 10, 0, 1, tzinfo=india),
        metadata={
            "z": decomposed_cafe,
            decomposed_cafe: "normalized key",
            "a": {"b": 2, "a": 1},
        },
    )
    same_event_different_representation = make_event(
        id="evt-canonical",
        content="caf\u00e9",
        event_time=datetime(2026, 8, 22, 4, 30, 0, 123456, tzinfo=UTC),
        transaction_time=datetime(2026, 8, 22, 4, 30, 1, tzinfo=UTC),
        metadata={
            "a": {"a": 1, "b": 2},
            "caf\u00e9": "normalized key",
            "z": "caf\u00e9",
        },
    )
    # The envelope has its declared ten-field order; only nested maps are sorted.
    expected = (
        "agent-context-engine:event:v1\0"
        '{"schema_version":"1","id":"evt-canonical",'
        '"namespace":"org:acme/project:alpha",'
        '"event_type":"user_message","actor_id":"user:42",'
        '"content":"caf\u00e9","source_type":"USER",'
        '"event_time":"2026-08-22T04:30:00.123456Z",'
        '"transaction_time":"2026-08-22T04:30:01.000000Z",'
        '"metadata":{"a":{"a":1,"b":2},"caf\u00e9":"normalized key",'
        '"z":"caf\u00e9"}}'
    ).encode("utf-8")

    assert canonical_serialize(event) == expected
    assert canonical_serialize(same_event_different_representation) == expected


@pytest.mark.parametrize(
    ("timestamp", "rendered"),
    [
        (
            PlatformDependentDatetime(1, 2, 3, 4, 5, 6, 7, tzinfo=UTC),
            "0001-02-03T04:05:06.000007Z",
        ),
        (
            PlatformDependentDatetime(999, 12, 31, 23, 59, 58, 999999, tzinfo=UTC),
            "0999-12-31T23:59:58.999999Z",
        ),
    ],
)
def test_canonical_serialization_zero_pads_early_years_without_platform_formatting(
    timestamp: datetime,
    rendered: str,
) -> None:
    event = make_event(event_time=timestamp, transaction_time=timestamp)
    expected = (
        "agent-context-engine:event:v1\0"
        '{"schema_version":"1","id":"evt-0001",'
        '"namespace":"org:acme/project:alpha",'
        '"event_type":"user_message","actor_id":"user:42",'
        '"content":"Continue the deployment diagnosis.","source_type":"USER",'
        f'"event_time":"{rendered}",'
        f'"transaction_time":"{rendered}",'
        '"metadata":{"request_id":"req-0001"}}'
    ).encode()

    assert canonical_serialize(event) == expected


def test_event_hash_is_deterministic_and_binds_the_previous_hash() -> None:
    event = make_event(id="evt-canonical", content="caf\u00e9")
    encoded = canonical_serialize(event)
    expected = hashlib.sha256(encoded + bytes.fromhex("0" * 64)).hexdigest()

    assert GENESIS_HASH == "0" * 64
    assert compute_event_hash(event, GENESIS_HASH) == expected
    assert compute_event_hash(event, GENESIS_HASH) == expected
    assert compute_event_hash(event, "1" * 64) != expected
    assert (
        compute_event_hash(make_event(id="evt-canonical", content="different"), GENESIS_HASH)
        != expected
    )


@pytest.mark.parametrize("previous_hash", ["", "not-a-hash", "0" * 63, "g" * 64, "A" * 64])
def test_event_hash_rejects_a_malformed_previous_hash(previous_hash: str) -> None:
    with pytest.raises(ValueError, match="previous_hash"):
        compute_event_hash(make_event(), previous_hash)


@pytest.mark.parametrize("previous_hash", [None, b"0" * 64])
def test_event_hash_rejects_a_non_string_previous_hash(previous_hash: object) -> None:
    with pytest.raises((TypeError, ValueError), match="previous_hash"):
        compute_event_hash(make_event(), previous_hash)


def test_canonical_serialization_rejects_a_non_event_value() -> None:
    with pytest.raises(TypeError, match="EventEnvelope"):
        canonical_serialize({"not": "an event"})


def make_stored_event(**overrides: object) -> StoredEvent:
    event = make_event()
    values: dict[str, object] = {
        "schema_version": event.schema_version,
        "id": event.id,
        "namespace": event.namespace,
        "event_type": event.event_type,
        "actor_id": event.actor_id,
        "content": event.content,
        "source_type": event.source_type,
        "event_time": event.event_time,
        "transaction_time": event.transaction_time,
        "metadata": event.metadata,
        "epoch_id": "epoch-1",
        "position": 1,
        "previous_hash": "0" * 64,
        "event_hash": "1" * 64,
    }
    values.update(overrides)
    return StoredEvent(**values)


@pytest.mark.parametrize("position", [True, "1", None, 0, -1])
def test_stored_event_rejects_an_invalid_ledger_position(position: object) -> None:
    with pytest.raises(ValueError, match="position"):
        make_stored_event(position=position)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("previous_hash", None),
        ("previous_hash", "A" * 64),
        ("previous_hash", "0" * 63),
        ("event_hash", None),
        ("event_hash", "g" * 64),
        ("event_hash", "1" * 65),
    ],
)
def test_stored_event_rejects_malformed_chain_hashes(field: str, value: object) -> None:
    with pytest.raises(ValueError, match=field):
        make_stored_event(**{field: value})
