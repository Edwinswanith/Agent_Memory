"""Versioned canonical event serialization and hashing."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from agent_context_engine.domain.events import (
    MAX_CANONICAL_EVENT_BYTES,
    EventEnvelope,
    FrozenJSONValue,
)
from agent_context_engine.errors import EventValidationError

DOMAIN_SEPARATOR = b"agent-context-engine:event:v1\x00"
GENESIS_HASH = "0" * 64
_LOWER_HEX_256 = re.compile(r"[0-9a-f]{64}\Z")


def _json_value(value: FrozenJSONValue) -> Any:
    if isinstance(value, Mapping):
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_json_value(item) for item in value]
    return value


def _timestamp(value: datetime) -> str:
    return (
        f"{value.year:04d}-{value.month:02d}-{value.day:02d}"
        f"T{value.hour:02d}:{value.minute:02d}:{value.second:02d}"
        f".{value.microsecond:06d}Z"
    )


def canonical_serialize(event: EventEnvelope) -> bytes:
    """Return the exact version-1 canonical bytes for an event envelope."""

    if not isinstance(event, EventEnvelope):
        raise TypeError("event must be an EventEnvelope")
    envelope = {
        "schema_version": event.schema_version,
        "id": event.id,
        "namespace": event.namespace,
        "event_type": event.event_type,
        "actor_id": event.actor_id,
        "content": _json_value(event.content),
        "source_type": event.source_type.value,
        "event_time": _timestamp(event.event_time),
        "transaction_time": _timestamp(event.transaction_time),
        "metadata": _json_value(event.metadata),
    }
    payload = json.dumps(
        envelope,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")
    canonical_bytes = DOMAIN_SEPARATOR + payload
    if len(canonical_bytes) > MAX_CANONICAL_EVENT_BYTES:
        raise EventValidationError("canonical event exceeds the maximum byte length")
    return canonical_bytes


def compute_event_hash(event: EventEnvelope, previous_hash: str) -> str:
    """Hash canonical event bytes together with the raw predecessor digest."""

    if not isinstance(previous_hash, str) or not _LOWER_HEX_256.fullmatch(previous_hash):
        raise ValueError("previous_hash must be 64 lowercase hexadecimal characters")
    return hashlib.sha256(canonical_serialize(event) + bytes.fromhex(previous_hash)).hexdigest()
