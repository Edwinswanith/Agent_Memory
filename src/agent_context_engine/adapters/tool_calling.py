"""Framework-neutral function/tool-calling adapter."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from agent_context_engine.memory import SQLiteMemoryEngine
from agent_context_engine.memory.model import MemoryRecord, MemorySearchResult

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
