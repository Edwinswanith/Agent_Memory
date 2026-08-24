"""Immutable canonical event types."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import TypeAlias

from agent_context_engine.errors import EventValidationError

MAX_IDENTIFIER_LENGTH = 512
MAX_JSON_DEPTH = 32
MAX_COLLECTION_MEMBERS = 10_000
MAX_CANONICAL_EVENT_BYTES = 1_048_576
MAX_SAFE_INTEGER = 2**53 - 1
# Unicode's stable recursive canonical decompositions contain at most four code points.
_MAX_CANONICAL_DECOMPOSITION_CODEPOINTS = 4

FrozenJSONScalar: TypeAlias = bool | int | str | None
FrozenJSONValue: TypeAlias = (
    FrozenJSONScalar | tuple["FrozenJSONValue", ...] | Mapping[str, "FrozenJSONValue"]
)


class SourceType(StrEnum):
    """Canonical provenance class derived by a trusted adapter."""

    USER = "USER"
    SYSTEM = "SYSTEM"
    TOOL = "TOOL"
    INFERRED = "INFERRED"
    EXTERNAL = "EXTERNAL"
    IMPORTED = "IMPORTED"


@dataclass(slots=True)
class _JSONBudget:
    """Shared traversal budget for an event's content and metadata."""

    members: int = 0
    scalar_utf8_bytes: int = 0

    def count_member(self, *, field: str) -> None:
        self.members += 1
        if self.members > MAX_COLLECTION_MEMBERS:
            raise EventValidationError(f"{field} exceeds the aggregate collection member limit")

    def count_scalar_bytes(self, byte_count: int, *, field: str) -> None:
        self.scalar_utf8_bytes += byte_count
        if self.scalar_utf8_bytes > MAX_CANONICAL_EVENT_BYTES:
            raise EventValidationError(f"{field} exceeds the aggregate scalar byte limit")


def _normalize_string(
    value: object,
    *,
    field: str,
    require_non_empty: bool,
    max_length: int | None = None,
    max_utf8_bytes: int | None = None,
    budget: _JSONBudget | None = None,
) -> str:
    if not isinstance(value, str):
        raise EventValidationError(f"{field} must be a string")
    if max_length is not None and len(value) > max_length * _MAX_CANONICAL_DECOMPOSITION_CODEPOINTS:
        raise EventValidationError(f"{field} exceeds the maximum identifier length")
    if (
        max_utf8_bytes is not None
        and len(value) > max_utf8_bytes * _MAX_CANONICAL_DECOMPOSITION_CODEPOINTS
    ):
        raise EventValidationError(f"{field} exceeds the maximum scalar byte length")
    normalized = unicodedata.normalize("NFC", value)
    try:
        encoded = normalized.encode("utf-8")
    except UnicodeEncodeError:
        raise EventValidationError(f"{field} contains invalid Unicode") from None
    if require_non_empty and not normalized.strip():
        raise EventValidationError(f"{field} must not be empty")
    if max_length is not None and len(normalized) > max_length:
        raise EventValidationError(f"{field} exceeds the maximum identifier length")
    if max_utf8_bytes is not None and len(encoded) > max_utf8_bytes:
        raise EventValidationError(f"{field} exceeds the maximum scalar byte length")
    if budget is not None:
        budget.count_scalar_bytes(len(encoded), field=field)
    return normalized


def _normalize_json(
    value: object,
    *,
    field: str,
    budget: _JSONBudget,
    container_depth: int = 0,
    active_containers: set[int] | None = None,
) -> FrozenJSONValue:
    if active_containers is None:
        active_containers = set()
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        if abs(value) > MAX_SAFE_INTEGER:
            raise EventValidationError(f"{field} integer is outside the safe range")
        return value
    if isinstance(value, str):
        return _normalize_string(
            value,
            field=field,
            require_non_empty=False,
            max_utf8_bytes=MAX_CANONICAL_EVENT_BYTES,
            budget=budget,
        )
    if isinstance(value, list):
        depth = container_depth + 1
        if depth > MAX_JSON_DEPTH:
            raise EventValidationError(f"{field} exceeds the maximum JSON depth")
        container_id = id(value)
        if container_id in active_containers:
            raise EventValidationError(f"{field} contains a cyclic JSON value")
        active_containers.add(container_id)
        try:
            normalized_sequence: list[FrozenJSONValue] = []
            for item in value:
                budget.count_member(field=field)
                normalized_sequence.append(
                    _normalize_json(
                        item,
                        field=field,
                        budget=budget,
                        container_depth=depth,
                        active_containers=active_containers,
                    )
                )
            return tuple(normalized_sequence)
        finally:
            active_containers.remove(container_id)
    if isinstance(value, Mapping):
        depth = container_depth + 1
        if depth > MAX_JSON_DEPTH:
            raise EventValidationError(f"{field} exceeds the maximum JSON depth")
        container_id = id(value)
        if container_id in active_containers:
            raise EventValidationError(f"{field} contains a cyclic JSON value")
        active_containers.add(container_id)
        try:
            normalized_mapping: dict[str, FrozenJSONValue] = {}
            for key, item in value.items():
                budget.count_member(field=field)
                normalized_key = _normalize_string(
                    key,
                    field=f"{field} key",
                    require_non_empty=False,
                    max_utf8_bytes=MAX_CANONICAL_EVENT_BYTES,
                    budget=budget,
                )
                if normalized_key in normalized_mapping:
                    raise EventValidationError(
                        f"{field} contains keys that collide after NFC normalization"
                    )
                normalized_mapping[normalized_key] = _normalize_json(
                    item,
                    field=field,
                    budget=budget,
                    container_depth=depth,
                    active_containers=active_containers,
                )
            return MappingProxyType(dict(sorted(normalized_mapping.items())))
        finally:
            active_containers.remove(container_id)
    raise EventValidationError(f"{field} contains an unsupported JSON value")


def _normalize_timestamp(value: object, *, field: str) -> datetime:
    if not isinstance(value, datetime):
        raise EventValidationError(f"{field} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise EventValidationError(f"{field} must be timezone-aware")
    try:
        return value.astimezone(UTC)
    except OverflowError:
        raise EventValidationError(f"{field} is outside the supported UTC range") from None


@dataclass(frozen=True, slots=True)
class EventEnvelope:
    """The ten immutable fields included in canonical event bytes."""

    schema_version: str
    id: str
    namespace: str
    event_type: str
    actor_id: str
    content: FrozenJSONValue
    source_type: SourceType
    event_time: datetime
    transaction_time: datetime
    metadata: Mapping[str, FrozenJSONValue]

    def __post_init__(self) -> None:
        budget = _JSONBudget()
        if not isinstance(self.schema_version, str):
            raise EventValidationError("schema_version must be a string")
        if self.schema_version != "1":
            raise EventValidationError("schema_version is not supported")
        if not isinstance(self.source_type, SourceType):
            raise EventValidationError("source_type must be a SourceType")
        if not isinstance(self.metadata, Mapping):
            raise EventValidationError("metadata must be a string-keyed object")

        object.__setattr__(self, "schema_version", "1")
        object.__setattr__(
            self,
            "id",
            _normalize_string(
                self.id,
                field="id",
                require_non_empty=True,
                max_length=MAX_IDENTIFIER_LENGTH,
            ),
        )
        object.__setattr__(
            self,
            "namespace",
            _normalize_string(
                self.namespace,
                field="namespace",
                require_non_empty=True,
                max_length=MAX_IDENTIFIER_LENGTH,
            ),
        )
        object.__setattr__(
            self,
            "event_type",
            _normalize_string(
                self.event_type,
                field="event_type",
                require_non_empty=True,
                max_length=MAX_IDENTIFIER_LENGTH,
            ),
        )
        object.__setattr__(
            self,
            "actor_id",
            _normalize_string(
                self.actor_id,
                field="actor_id",
                require_non_empty=True,
                max_length=MAX_IDENTIFIER_LENGTH,
            ),
        )
        object.__setattr__(
            self,
            "content",
            _normalize_json(self.content, field="content", budget=budget),
        )
        object.__setattr__(
            self,
            "event_time",
            _normalize_timestamp(self.event_time, field="event_time"),
        )
        object.__setattr__(
            self,
            "transaction_time",
            _normalize_timestamp(self.transaction_time, field="transaction_time"),
        )
        normalized_metadata = _normalize_json(
            self.metadata,
            field="metadata",
            budget=budget,
        )
        if not isinstance(normalized_metadata, Mapping):  # pragma: no cover - guarded above
            raise EventValidationError("metadata must be a string-keyed object")
        object.__setattr__(self, "metadata", normalized_metadata)


@dataclass(frozen=True, slots=True)
class StoredEvent(EventEnvelope):
    """An event together with its immutable ledger record attributes."""

    epoch_id: str
    position: int
    previous_hash: str
    event_hash: str

    def __post_init__(self) -> None:
        EventEnvelope.__post_init__(self)
        object.__setattr__(
            self,
            "epoch_id",
            _normalize_string(
                self.epoch_id,
                field="epoch_id",
                require_non_empty=True,
                max_length=MAX_IDENTIFIER_LENGTH,
            ),
        )
        if not isinstance(self.position, int) or isinstance(self.position, bool):
            raise EventValidationError("position must be an integer")
        if self.position < 1:
            raise EventValidationError("position must be positive")
        for field in ("previous_hash", "event_hash"):
            value = getattr(self, field)
            if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
                raise EventValidationError(f"{field} must be 64 lowercase hexadecimal characters")
