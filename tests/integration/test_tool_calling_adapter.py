from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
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


class _BackendIndependentMemoryEngine:
    """Structural adapter used to prove tools do not require the SQLite concrete type."""

    def __init__(self, delegate: SQLiteMemoryEngine) -> None:
        self._delegate = delegate

    @property
    def namespace(self) -> str:
        return self._delegate.namespace

    def remember(self, *args: object, **kwargs: object) -> object:
        return self._delegate.remember(*args, **kwargs)  # type: ignore[arg-type]

    def search(self, *args: object, **kwargs: object) -> object:
        return self._delegate.search(*args, **kwargs)  # type: ignore[arg-type]

    def compile_context(self, *args: object, **kwargs: object) -> object:
        return self._delegate.compile_context(*args, **kwargs)  # type: ignore[arg-type]

    def get_current(self, *args: object, **kwargs: object) -> object:
        return self._delegate.get_current(*args, **kwargs)  # type: ignore[arg-type]

    def get_as_of(self, *args: object, **kwargs: object) -> object:
        return self._delegate.get_as_of(*args, **kwargs)  # type: ignore[arg-type]

    def get_as_known_at(self, *args: object, **kwargs: object) -> object:
        return self._delegate.get_as_known_at(*args, **kwargs)  # type: ignore[arg-type]

    def explain_claim(self, *args: object, **kwargs: object) -> object:
        return self._delegate.explain_claim(*args, **kwargs)  # type: ignore[arg-type]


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
        "memory_explain_claim",
        "memory_get_claim_as_known_at",
        "memory_get_claim_as_of",
        "memory_get_current_claim",
        "memory_remember",
        "memory_search",
        "memory_compile_context",
    }


def test_tool_calling_adapter_accepts_a_structural_memory_backend(tmp_path: Path) -> None:
    engine, _ = adapter(tmp_path)
    tools = ToolCallingMemoryAdapter(_BackendIndependentMemoryEngine(engine))  # type: ignore[arg-type]
    try:
        result = json.loads(
            tools.execute(
                "memory_remember",
                {"text": "Ada avoids peanuts.", "memory_id": "diet"},
                operation_id="backend-neutral-1",
            )
        )
    finally:
        engine.close()

    assert result["memory"]["memory_id"] == "diet"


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


def test_tool_calling_adapter_resolves_current_historical_and_knowledge_time_claims(
    tmp_path: Path,
) -> None:
    engine, tools = adapter(tmp_path)
    valid_from = datetime(2026, 1, 1, tzinfo=UTC)
    changed_at = datetime(2026, 7, 1, tzinfo=UTC)
    try:
        original = engine.remember_claim(
            subject_id="project:atlas",
            predicate="production_region",
            value="eu-west-1",
            claim_id="atlas-region-eu",
            operation_id="claim-original",
            valid_from=valid_from,
        )
        corrected = engine.correct_claim(
            original.claim_id,
            "us-east-1",
            claim_id="atlas-region-us",
            operation_id="claim-corrected",
            valid_from=changed_at,
        )
        current = json.loads(
            tools.execute(
                "memory_get_current_claim",
                {"subject_id": "project:atlas", "predicate": "production_region"},
            )
        )
        historical = json.loads(
            tools.execute(
                "memory_get_claim_as_of",
                {
                    "subject_id": "project:atlas",
                    "predicate": "production_region",
                    "valid_at": (changed_at - timedelta(days=1)).isoformat(),
                },
            )
        )
        known = json.loads(
            tools.execute(
                "memory_get_claim_as_known_at",
                {
                    "subject_id": "project:atlas",
                    "predicate": "production_region",
                    "known_at": corrected.transaction_from.isoformat(),
                    "valid_at": changed_at.isoformat(),
                },
            )
        )
        explanation = json.loads(
            tools.execute("memory_explain_claim", {"claim_id": corrected.claim_id})
        )
    finally:
        engine.close()

    assert current["claim"]["claim_id"] == corrected.claim_id
    assert historical["claim"]["claim_id"] == original.claim_id
    assert known["claim"]["claim_id"] == corrected.claim_id
    assert explanation["claim"]["source_event_hash"] == corrected.source_event_hash
    assert explanation["lineage_claim_ids"] == [original.claim_id, corrected.claim_id]


def test_temporal_tools_reject_model_controlled_scope_and_naive_datetime(tmp_path: Path) -> None:
    engine, tools = adapter(tmp_path)
    try:
        with pytest.raises(ValueError, match="unsupported"):
            tools.execute(
                "memory_get_current_claim",
                {
                    "subject_id": "project:atlas",
                    "predicate": "production_region",
                    "namespace": "tenant:other",
                },
            )
        with pytest.raises(ValueError, match="timezone-aware"):
            tools.execute(
                "memory_get_claim_as_of",
                {
                    "subject_id": "project:atlas",
                    "predicate": "production_region",
                    "valid_at": "2026-03-15T00:00:00",
                },
            )
    finally:
        engine.close()
