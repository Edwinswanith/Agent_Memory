"""Framework-neutral function/tool-calling adapter."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from agent_context_engine.memory import SQLiteMemoryEngine
from agent_context_engine.memory.model import ClaimRecord, MemoryRecord, MemorySearchResult

TOOL_DEFINITIONS: tuple[dict[str, object], ...] = (
    {
        "name": "memory_remember",
        "description": "Store or update one durable memory fact.",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "memory_id": {"type": "string"},
            },
            "required": ["text"],
            "additionalProperties": False,
        },
    },
    {
        "name": "memory_search",
        "description": "Find current memory evidence relevant to a query.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "top_k": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "memory_compile_context",
        "description": "Compile bounded, attributable memory evidence for a model prompt.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "top_k": {"type": "integer", "minimum": 1, "maximum": 100},
                "max_chars": {"type": "integer", "minimum": 256},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "memory_get_current_claim",
        "description": "Get the currently valid structured claim in the trusted scope.",
        "parameters": {
            "type": "object",
            "properties": {
                "subject_id": {"type": "string"},
                "predicate": {"type": "string"},
            },
            "required": ["subject_id", "predicate"],
            "additionalProperties": False,
        },
    },
    {
        "name": "memory_get_claim_as_of",
        "description": "Get the claim valid at one explicit RFC 3339 domain time.",
        "parameters": {
            "type": "object",
            "properties": {
                "subject_id": {"type": "string"},
                "predicate": {"type": "string"},
                "valid_at": {"type": "string", "format": "date-time"},
            },
            "required": ["subject_id", "predicate", "valid_at"],
            "additionalProperties": False,
        },
    },
    {
        "name": "memory_get_claim_as_known_at",
        "description": "Get the claim known at a transaction time for an optional validity time.",
        "parameters": {
            "type": "object",
            "properties": {
                "subject_id": {"type": "string"},
                "predicate": {"type": "string"},
                "known_at": {"type": "string", "format": "date-time"},
                "valid_at": {"type": "string", "format": "date-time"},
            },
            "required": ["subject_id", "predicate", "known_at"],
            "additionalProperties": False,
        },
    },
    {
        "name": "memory_explain_claim",
        "description": "Get verified provenance and supersession lineage for one claim.",
        "parameters": {
            "type": "object",
            "properties": {"claim_id": {"type": "string"}},
            "required": ["claim_id"],
            "additionalProperties": False,
        },
    },
)


class ToolCallingMemoryAdapter:
    """Dispatch validated model tool calls into one trusted engine scope."""

    def __init__(self, engine: SQLiteMemoryEngine) -> None:
        if not isinstance(engine, SQLiteMemoryEngine):
            raise TypeError("engine must be a SQLiteMemoryEngine")
        self._engine = engine

    @property
    def tool_definitions(self) -> tuple[dict[str, object], ...]:
        """Return fresh JSON-compatible tool schemas for an LLM client."""

        return tuple(json.loads(json.dumps(definition)) for definition in TOOL_DEFINITIONS)

    def execute(
        self,
        tool_name: str,
        arguments: Mapping[str, object],
        *,
        operation_id: str | None = None,
    ) -> str:
        """Execute one tool call and return compact JSON suitable for a tool result."""

        if not isinstance(arguments, Mapping):
            raise TypeError("arguments must be a mapping")
        if tool_name == "memory_remember":
            if operation_id is None:
                raise ValueError("operation_id is required for memory_remember")
            _only(arguments, {"text", "memory_id"})
            text = _string(arguments, "text")
            memory_id = _optional_string(arguments, "memory_id")
            record = self._engine.remember(
                text,
                memory_id=memory_id,
                operation_id=operation_id,
            )
            payload: object = {"memory": _record_payload(record)}
        elif tool_name == "memory_search":
            _only(arguments, {"query", "top_k"})
            query = _string(arguments, "query")
            top_k = _integer(arguments, "top_k", default=5)
            payload = {
                "results": [
                    _result_payload(result) for result in self._engine.search(query, top_k=top_k)
                ]
            }
        elif tool_name == "memory_compile_context":
            _only(arguments, {"query", "top_k", "max_chars"})
            compiled = self._engine.compile_context(
                _string(arguments, "query"),
                top_k=_integer(arguments, "top_k", default=8),
                max_chars=_integer(arguments, "max_chars", default=4_000),
            )
            payload = {
                "context": compiled.text,
                "estimated_tokens": compiled.estimated_tokens,
                "omitted_count": compiled.omitted_count,
            }
        elif tool_name == "memory_get_current_claim":
            _only(arguments, {"subject_id", "predicate"})
            claim = self._engine.get_current(
                _string(arguments, "subject_id"),
                _string(arguments, "predicate"),
            )
            payload = {"claim": None if claim is None else _claim_payload(claim)}
        elif tool_name == "memory_get_claim_as_of":
            _only(arguments, {"subject_id", "predicate", "valid_at"})
            claim = self._engine.get_as_of(
                _string(arguments, "subject_id"),
                _string(arguments, "predicate"),
                _datetime(arguments, "valid_at"),
            )
            payload = {"claim": None if claim is None else _claim_payload(claim)}
        elif tool_name == "memory_get_claim_as_known_at":
            _only(arguments, {"subject_id", "predicate", "known_at", "valid_at"})
            claim = self._engine.get_as_known_at(
                _string(arguments, "subject_id"),
                _string(arguments, "predicate"),
                _datetime(arguments, "known_at"),
                valid_at=_optional_datetime(arguments, "valid_at"),
            )
            payload = {"claim": None if claim is None else _claim_payload(claim)}
        elif tool_name == "memory_explain_claim":
            _only(arguments, {"claim_id"})
            explanation = self._engine.explain_claim(_string(arguments, "claim_id"))
            payload = {
                "claim": _claim_payload(explanation.claim),
                "lineage_claim_ids": [claim.claim_id for claim in explanation.lineage],
                "source_event_hash": explanation.source_event.event_hash,
                "source_event_id": explanation.source_event.id,
            }
        else:
            raise ValueError("unknown memory tool")
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _only(arguments: Mapping[str, object], allowed: set[str]) -> None:
    if set(arguments) - allowed:
        raise ValueError("tool arguments contain unsupported fields")


def _string(arguments: Mapping[str, object], key: str) -> str:
    value = arguments.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} must be a non-empty string")
    return value


def _optional_string(arguments: Mapping[str, object], key: str) -> str | None:
    value = arguments.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} must be a non-empty string")
    return value


def _integer(arguments: Mapping[str, object], key: str, *, default: int) -> int:
    value = arguments.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"{key} must be an integer")
    return value


def _datetime(arguments: Mapping[str, object], key: str) -> datetime:
    value = _string(arguments, key)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{key} must be an RFC 3339 datetime") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{key} must be timezone-aware")
    return parsed


def _optional_datetime(arguments: Mapping[str, object], key: str) -> datetime | None:
    return None if arguments.get(key) is None else _datetime(arguments, key)


def _record_payload(record: MemoryRecord) -> dict[str, Any]:
    return {
        "active": record.active,
        "ledger_position": record.ledger_position,
        "memory_id": record.memory_id,
        "source_event_hash": record.source_event_hash,
        "source_event_id": record.source_event_id,
        "text": record.text,
    }


def _result_payload(result: MemorySearchResult) -> dict[str, Any]:
    return {
        "channel": result.channel,
        "memory": _record_payload(result.memory),
        "score": result.score,
    }


def _claim_payload(claim: ClaimRecord) -> dict[str, Any]:
    return {
        "actor_id": claim.actor_id,
        "authority": claim.authority,
        "claim_id": claim.claim_id,
        "ledger_position": claim.ledger_position,
        "predicate": claim.predicate,
        "source_event_hash": claim.source_event_hash,
        "source_event_id": claim.source_event_id,
        "source_type": claim.source_type.value,
        "status": claim.status.value,
        "subject_id": claim.subject_id,
        "supersedes": claim.supersedes,
        "transaction_from": claim.transaction_from.isoformat(),
        "transaction_to": (
            None if claim.transaction_to is None else claim.transaction_to.isoformat()
        ),
        "trust": claim.trust.value,
        "valid_from": claim.valid_from.isoformat(),
        "valid_to": None if claim.valid_to is None else claim.valid_to.isoformat(),
        "value": claim.value,
        "value_type": claim.value_type,
    }
