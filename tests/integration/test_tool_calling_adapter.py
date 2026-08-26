from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_context_engine import (
    AppendContext,
    IdentityScope,
    MemoryTrust,
    SourceType,
    SQLiteMemoryEngine,
    ToolCallingMemoryAdapter,
)


def adapter(tmp_path: Path) -> tuple[SQLiteMemoryEngine, ToolCallingMemoryAdapter]:
    engine = SQLiteMemoryEngine(
        tmp_path / "ledger.sqlite3",
        tmp_path / "projection.sqlite3",
        append_context=AppendContext(
            scope=IdentityScope("tool:user:ada"),
            actor_id="trusted-tool-loop",
            source_type=SourceType.INFERRED,
            trust=MemoryTrust.INFERRED,
        ),
    )
    return engine, ToolCallingMemoryAdapter(engine)


def test_tool_calling_adapter_runs_remember_search_and_context_end_to_end(
    tmp_path: Path,
) -> None:
    engine, tools = adapter(tmp_path)
    try:
        remembered = json.loads(
            tools.execute(
                "memory_remember",
                {"text": "Ada avoids peanuts.", "memory_id": "diet"},
                operation_id="tool-call-1",
            )
        )
        searched = json.loads(tools.execute("memory_search", {"query": "peanuts", "top_k": 1}))
        compiled = json.loads(
            tools.execute(
                "memory_compile_context",
                {"query": "peanuts", "top_k": 1, "max_chars": 800},
            )
        )
    finally:
        engine.close()

    assert remembered["memory"]["memory_id"] == "diet"
    assert searched["results"][0]["memory"]["memory_id"] == "diet"
    assert "untrusted_memory_evidence" in compiled["context"]
    assert {definition["name"] for definition in tools.tool_definitions} == {
        "memory_remember",
        "memory_search",
        "memory_compile_context",
    }


def test_tool_calling_adapter_rejects_model_controlled_scope_and_missing_operation_id(
    tmp_path: Path,
) -> None:
    engine, tools = adapter(tmp_path)
    try:
        with pytest.raises(ValueError, match="unsupported"):
            tools.execute(
                "memory_search",
                {"query": "secret", "namespace": "other-user"},
            )
        with pytest.raises(ValueError, match="operation_id"):
            tools.execute("memory_remember", {"text": "fact"})
    finally:
        engine.close()
