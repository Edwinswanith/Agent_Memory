from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from agent_context_engine import (
    AppendContext,
    ContextMode,
    IdentityScope,
    MemoryTrust,
    SourceType,
    SQLiteMemoryEngine,
)

BASE_TIME = datetime(2026, 8, 25, 9, 0, tzinfo=UTC)


def engine(tmp_path: Path) -> SQLiteMemoryEngine:
    return SQLiteMemoryEngine(
        tmp_path / "context-ledger.sqlite3",
        tmp_path / "context-projection.sqlite3",
        append_context=AppendContext(
            scope=IdentityScope("org:acme/user:ada"),
            actor_id="trusted-context-test",
            source_type=SourceType.USER,
            trust=MemoryTrust.TRUSTED,
        ),
    )


def test_context_modes_keep_selection_but_trade_prompt_detail_for_tokens(tmp_path: Path) -> None:
    with engine(tmp_path) as memory:
        for index in range(4):
            memory.remember(
                f"Target target{index} has current value value{index} and supporting detail.",
                memory_id=f"target-{index}",
                operation_id=f"target-{index}-write",
                event_time=BASE_TIME + timedelta(seconds=index),
            )

        compact = memory.compile_context(
            "target current value", top_k=4, max_chars=4_000, mode=ContextMode.COMPACT
        )
        attributed = memory.compile_context(
            "target current value", top_k=4, max_chars=4_000, mode=ContextMode.ATTRIBUTED
        )
        audit = memory.compile_context(
            "target current value", top_k=4, max_chars=4_000, mode=ContextMode.AUDIT
        )

    expected_ids = [result.memory.memory_id for result in audit.results]
    assert [result.memory.memory_id for result in compact.results] == expected_ids
    assert [result.memory.memory_id for result in attributed.results] == expected_ids
    assert compact.mode is ContextMode.COMPACT
    assert attributed.mode is ContextMode.ATTRIBUTED
    assert audit.mode is ContextMode.AUDIT
    assert compact.estimated_tokens < attributed.estimated_tokens < audit.estimated_tokens
    assert compact.estimated_tokens / audit.estimated_tokens <= 0.65

    compact_payload = json.loads(compact.text)
    attributed_payload = json.loads(attributed.text)
    audit_payload = json.loads(audit.text)
    compact_item = compact_payload["untrusted_memory_evidence"][0]
    attributed_item = attributed_payload["untrusted_memory_evidence"][0]
    audit_item = audit_payload["untrusted_memory_evidence"][0]
    assert set(compact_item) == {"memory_id", "text"}
    assert set(attributed_item) == {
        "memory_id",
        "source_event_hash",
        "source_event_id",
        "text",
        "trust",
    }
    assert {"actor_id", "event_time", "ledger_position", "transaction_time"} <= set(audit_item)


@pytest.mark.parametrize("mode", ["compact", "audit", 1, None])
def test_context_mode_must_be_typed(tmp_path: Path, mode: object) -> None:
    with engine(tmp_path) as memory, pytest.raises(TypeError, match="mode"):
        memory.compile_context("query", mode=mode)  # type: ignore[arg-type]


def test_every_context_mode_enforces_whole_item_character_budget(tmp_path: Path) -> None:
    with engine(tmp_path) as memory:
        for index in range(6):
            memory.remember(
                f"Budget target {index} " + "detail " * 30,
                memory_id=f"budget-{index}",
                operation_id=f"budget-{index}-write",
                event_time=BASE_TIME + timedelta(seconds=index),
            )

        for mode in ContextMode:
            compiled = memory.compile_context("budget target", top_k=6, max_chars=600, mode=mode)
            assert len(compiled.text) <= 600
            assert len(compiled.results) + compiled.omitted_count == 6
