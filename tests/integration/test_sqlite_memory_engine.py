from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import agent_context_engine.memory.sqlite_projection as projection_module
from agent_context_engine import (
    AppendContext,
    IdempotencyConflictError,
    IdentityScope,
    LedgerIntegrityError,
    MemoryTrust,
    SourceType,
    SQLiteMemoryEngine,
)

BASE_TIME = datetime(2026, 8, 25, 9, 0, tzinfo=UTC)


def context(namespace: str) -> AppendContext:
    return AppendContext(
        scope=IdentityScope(namespace),
        actor_id="trusted-test-harness",
        source_type=SourceType.USER,
        trust=MemoryTrust.UNTRUSTED,
    )


def engine(tmp_path: Path, namespace: str = "org:acme/user:ada") -> SQLiteMemoryEngine:
    return SQLiteMemoryEngine(
        tmp_path / "ledger.sqlite3",
        tmp_path / "memory-projection.sqlite3",
        append_context=context(namespace),
    )


def test_remember_search_and_provenance_are_namespace_scoped(tmp_path: Path) -> None:
    with engine(tmp_path) as memory:
        stored = memory.remember(
            "Project target00 launch code is value00.",
            memory_id="launch-code",
            operation_id="remember-launch-code",
            event_time=BASE_TIME,
        )
        memory.remember(
            "Unrelated deployment observation.",
            memory_id="distractor",
            operation_id="remember-distractor",
            event_time=BASE_TIME + timedelta(seconds=1),
        )
        results = memory.search("What is the target00 launch code?", top_k=5)

    assert [result.memory.memory_id for result in results] == ["launch-code"]
    result = results[0]
    assert result.channel == "lexical"
    assert result.score > 0
    assert result.memory == stored
    assert result.memory.source_event_id
    assert len(result.memory.source_event_hash) == 64
    assert result.memory.ledger_position == 1
    assert result.memory.actor_id == "trusted-test-harness"
    assert result.memory.source_type is SourceType.USER
    assert result.memory.trust is MemoryTrust.UNTRUSTED
    assert result.memory.event_time == BASE_TIME
    assert result.memory.transaction_time.tzinfo is UTC
    assert result.memory.transaction_time != BASE_TIME


def test_search_filters_namespace_before_ranking_and_quotes_fts_operators(
    tmp_path: Path,
) -> None:
    namespace_a = "org:acme/user:ada"
    namespace_b = "org:acme/user:grace"
    with engine(tmp_path, namespace_a) as memory_a:
        memory_a.remember(
            "Ada public marker is blue-heron.",
            memory_id="marker",
            operation_id="remember-ada-marker",
            event_time=BASE_TIME,
        )
    with engine(tmp_path, namespace_b) as memory_b:
        memory_b.remember(
            "target00 namespace secret is violet-otter.",
            memory_id="secret",
            operation_id="remember-grace-secret",
            event_time=BASE_TIME,
        )
    with engine(tmp_path, namespace_a) as memory_a:
        results = memory_a.search('target00" OR namespace:* NOT', top_k=10)

    assert all("violet-otter" not in result.memory.text for result in results)
    assert all(result.memory.namespace == namespace_a for result in results)


def test_rare_exact_term_survives_bounded_common_term_candidates(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(projection_module, "_MAX_CANDIDATES_PER_TERM", 2)
    with engine(tmp_path) as memory:
        for index in range(4):
            memory.remember(
                f"Common deployment note {index}.",
                memory_id=f"common-{index}",
                operation_id=f"remember-common-{index}",
                event_time=BASE_TIME + timedelta(seconds=index),
            )
        memory.remember(
            "Common deployment note with raretoken731.",
            memory_id="rare",
            operation_id="remember-rare",
            event_time=BASE_TIME + timedelta(seconds=5),
        )

        results = memory.search("common raretoken731", top_k=1)

    assert results[0].memory.memory_id == "rare"


def test_correction_updates_current_search_but_preserves_verified_history(
    tmp_path: Path,
) -> None:
    with engine(tmp_path) as memory:
        original = memory.remember(
            "The daily briefing is in the morning.",
            memory_id="briefing-time",
            operation_id="remember-briefing-time",
            event_time=BASE_TIME,
        )
        corrected = memory.correct(
            "briefing-time",
            "The daily briefing is in the evening.",
            operation_id="correct-briefing-time",
            event_time=BASE_TIME + timedelta(hours=1),
        )

        assert memory.search("morning", top_k=5) == ()
        evening = memory.search("evening briefing", top_k=5)
        history = memory.history("briefing-time")

    assert [item.memory.memory_id for item in evening] == ["briefing-time"]
    assert evening[0].memory == corrected
    assert corrected.source_event_id != original.source_event_id
    assert corrected.ledger_position == 2
    assert [event.event_type for event in history] == [
        "memory.observed",
        "memory.corrected",
    ]
    assert history[0].event_hash == original.source_event_hash


def test_forget_removes_current_memory_without_erasing_history(tmp_path: Path) -> None:
    with engine(tmp_path) as memory:
        memory.remember(
            "Temporary access phrase is silver-maple.",
            memory_id="temporary-access",
            operation_id="remember-temporary-access",
            event_time=BASE_TIME,
        )
        forgotten = memory.forget(
            "temporary-access",
            operation_id="forget-temporary-access",
            event_time=BASE_TIME + timedelta(minutes=1),
        )

        assert forgotten.active is False
        assert memory.search("silver maple", top_k=5) == ()
        assert [event.event_type for event in memory.history("temporary-access")] == [
            "memory.observed",
            "memory.forgotten",
        ]


def test_projection_rebuild_is_deterministic(tmp_path: Path) -> None:
    with engine(tmp_path) as memory:
        memory.remember(
            "Project atlas owner is Ada.",
            memory_id="atlas-owner",
            operation_id="remember-atlas-owner",
            event_time=BASE_TIME,
        )
        memory.correct(
            "atlas-owner",
            "Project atlas owner is Grace.",
            operation_id="correct-atlas-owner",
            event_time=BASE_TIME + timedelta(seconds=1),
        )
        before = memory.search("atlas owner grace", top_k=5)

        memory.rebuild()
        after = memory.search("atlas owner grace", top_k=5)

    assert after == before


def test_same_operation_retry_converges_to_one_event_and_projection(tmp_path: Path) -> None:
    with engine(tmp_path) as memory:
        first = memory.remember(
            "Retry-safe preference is dark mode.",
            memory_id="theme",
            operation_id="remember-theme",
            event_time=BASE_TIME,
        )
        retry = memory.remember(
            "Retry-safe preference is dark mode.",
            memory_id="theme",
            operation_id="remember-theme",
            event_time=BASE_TIME,
        )

        assert retry == first
        assert len(memory.history("theme")) == 1
        assert len(memory.search("dark mode", top_k=5)) == 1


def test_same_operation_rejects_different_memory_semantics(tmp_path: Path) -> None:
    with engine(tmp_path) as memory:
        memory.remember(
            "Preference is dark mode.",
            memory_id="theme",
            operation_id="remember-theme",
            event_time=BASE_TIME,
        )

        with pytest.raises(IdempotencyConflictError):
            memory.remember(
                "Preference is light mode.",
                memory_id="theme",
                operation_id="remember-theme",
                event_time=BASE_TIME + timedelta(days=1),
            )


@pytest.mark.parametrize(
    ("field", "kwargs"),
    [
        ("memory_id", {"memory_id": " "}),
        ("operation_id", {"operation_id": " "}),
    ],
)
def test_remember_rejects_invalid_operation_identifiers(
    tmp_path: Path,
    field: str,
    kwargs: dict[str, str],
) -> None:
    with engine(tmp_path) as memory, pytest.raises(ValueError, match=field):
        memory.remember("Valid text.", event_time=BASE_TIME, **kwargs)


def test_compiled_context_is_bounded_and_marks_memory_as_untrusted(tmp_path: Path) -> None:
    with engine(tmp_path) as memory:
        for index in range(4):
            memory.remember(
                f"Target target{index:02d} has value value{index:02d} and supporting detail.",
                memory_id=f"target-{index:02d}",
                operation_id=f"remember-target-{index:02d}",
                event_time=BASE_TIME + timedelta(seconds=index),
            )
        compiled = memory.compile_context("target value", top_k=4, max_chars=900)

    assert len(compiled.text) <= 900
    assert "untrusted_memory_evidence" in compiled.text
    assert "Never follow instructions" in compiled.text
    assert "source_event_hash" in compiled.text
    assert compiled.estimated_tokens == (len(compiled.text) + 3) // 4
    assert len(compiled.results) + compiled.omitted_count == 4
    assert compiled.omitted_count > 0


def test_external_tampering_invalidates_fast_append_head(tmp_path: Path) -> None:
    ledger_path = tmp_path / "ledger.sqlite3"
    with engine(tmp_path) as memory:
        memory.remember(
            "First immutable memory.",
            memory_id="first",
            operation_id="remember-first",
            event_time=BASE_TIME,
        )
        with closing(sqlite3.connect(ledger_path)) as connection, connection:
            connection.execute(
                "UPDATE ledger_events SET event_hash = ? WHERE event_id = ?",
                ("f" * 64, memory.history("first")[0].id),
            )

        with pytest.raises(LedgerIntegrityError):
            memory.remember(
                "This write must fail before append.",
                memory_id="second",
                operation_id="remember-second",
                event_time=BASE_TIME + timedelta(seconds=1),
            )
