from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from agent_context_engine import (
    AppendContext,
    EmbeddingProvider,
    EventEnvelope,
    IdempotencyConflictError,
    IdentityScope,
    LedgerIntegrityError,
    MemoryTrust,
    ProjectionError,
    SourceType,
    SQLiteEventLedger,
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


def test_memory_engine_finalizer_closes_ledger_and_projection(tmp_path: Path) -> None:
    memory = engine(tmp_path)
    ledger_connection = memory._ledger._connection
    projection_connection = memory._projection._connection

    memory.__del__()

    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        ledger_connection.execute("SELECT 1")
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        projection_connection.execute("SELECT 1")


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


def test_rare_exact_term_ranks_above_common_term(tmp_path: Path) -> None:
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


def test_operation_id_cannot_be_reused_for_a_different_mutation_type(tmp_path: Path) -> None:
    with engine(tmp_path) as memory:
        memory.remember(
            "Retry-safe preference is dark mode.",
            memory_id="theme",
            operation_id="shared-operation",
            event_time=BASE_TIME,
        )

        with pytest.raises(IdempotencyConflictError):
            memory.forget(
                "theme",
                operation_id="shared-operation",
                event_time=BASE_TIME + timedelta(seconds=1),
            )

        assert memory.search("dark mode", top_k=1)[0].memory.active is True
        assert [event.event_type for event in memory.history("theme")] == ["memory.observed"]


def test_old_operation_retry_returns_original_receipt_without_reverting_current(
    tmp_path: Path,
) -> None:
    with engine(tmp_path) as memory:
        original = memory.remember(
            "Original preference is dark mode.",
            memory_id="theme",
            operation_id="theme-original",
            event_time=BASE_TIME,
        )
        memory.correct(
            "theme",
            "Current preference is light mode.",
            operation_id="theme-correction",
            event_time=BASE_TIME + timedelta(seconds=1),
        )

        retry = memory.remember(
            "Original preference is dark mode.",
            memory_id="theme",
            operation_id="theme-original",
            event_time=BASE_TIME,
        )

        assert retry == original
        assert memory.search("dark mode", top_k=1)[0].memory.text.startswith("Current")
        assert memory.search("light mode", top_k=1)[0].memory.text.startswith("Current")


def test_remember_existing_id_becomes_correction_and_fresh_projection_recovers(
    tmp_path: Path,
) -> None:
    ledger_path = tmp_path / "ledger.sqlite3"
    first_projection = tmp_path / "first-projection.sqlite3"
    with SQLiteMemoryEngine(
        ledger_path,
        first_projection,
        append_context=context("org:acme/user:ada"),
    ) as memory:
        memory.remember(
            "Ada prefers dark mode.",
            memory_id="theme",
            operation_id="theme-dark",
            event_time=BASE_TIME,
        )
        updated = memory.remember(
            "Ada prefers light mode.",
            memory_id="theme",
            operation_id="theme-light",
            event_time=BASE_TIME + timedelta(seconds=1),
        )
        assert updated.text == "Ada prefers light mode."
        assert [event.event_type for event in memory.history("theme")] == [
            "memory.observed",
            "memory.corrected",
        ]

    with SQLiteMemoryEngine(
        ledger_path,
        tmp_path / "fresh-projection.sqlite3",
        append_context=context("org:acme/user:ada"),
    ) as reopened:
        assert reopened.search("light mode", top_k=1)[0].memory.text.endswith("light mode.")


def test_independent_worker_projections_catch_up_before_writes_and_reads(tmp_path: Path) -> None:
    ledger_path = tmp_path / "ledger.sqlite3"
    worker_a = SQLiteMemoryEngine(
        ledger_path,
        tmp_path / "projection-a.sqlite3",
        append_context=context("org:acme/user:ada"),
    )
    worker_b = SQLiteMemoryEngine(
        ledger_path,
        tmp_path / "projection-b.sqlite3",
        append_context=context("org:acme/user:ada"),
    )
    try:
        worker_a.remember(
            "Alpha deployment fact.",
            memory_id="alpha",
            operation_id="worker-a-alpha",
            event_time=BASE_TIME,
        )
        worker_b.remember(
            "Beta deployment fact.",
            memory_id="beta",
            operation_id="worker-b-beta",
            event_time=BASE_TIME + timedelta(seconds=1),
        )

        assert [row.memory.memory_id for row in worker_b.search("alpha", top_k=5)] == ["alpha"]
        assert [row.memory.memory_id for row in worker_a.search("beta", top_k=5)] == ["beta"]
    finally:
        worker_a.close()
        worker_b.close()


class _ConceptEmbedder:
    model_id = "test-concepts-v1"
    dimensions = 3

    def embed_document(self, text: str) -> tuple[float, ...]:
        lowered = text.casefold()
        food = ("vegetarian", "allergic", "peanut", "food", "restriction")
        vehicle = ("vehicle", "car", "owns")
        management = ("manager", "reports")
        return (
            float(any(term in lowered for term in food)),
            float(any(term in lowered for term in vehicle)),
            float(any(term in lowered for term in management)),
        )

    def embed_query(self, text: str) -> tuple[float, ...]:
        return self.embed_document(text)


def test_embedder_protocol_and_rrf_surface_allergy_for_paraphrase(tmp_path: Path) -> None:
    embedder: EmbeddingProvider = _ConceptEmbedder()
    with SQLiteMemoryEngine(
        tmp_path / "ledger.sqlite3",
        tmp_path / "projection.sqlite3",
        append_context=context("org:acme/user:ada"),
        embedder=embedder,
    ) as memory:
        memory.remember(
            "Ada is vegetarian and allergic to peanuts.",
            memory_id="diet",
            operation_id="remember-diet",
            event_time=BASE_TIME,
        )
        memory.remember(
            "Ada reports to manager Grace.",
            memory_id="manager",
            operation_id="remember-manager",
            event_time=BASE_TIME + timedelta(seconds=1),
        )
        memory.remember(
            "Ada owns a blue car.",
            memory_id="vehicle",
            operation_id="remember-vehicle",
            event_time=BASE_TIME + timedelta(seconds=2),
        )

        results = memory.search("Any food restrictions I should know about?", top_k=3)

    assert results[0].memory.memory_id == "diet"
    assert results[0].channel == "hybrid"


def test_crash_gap_is_caught_up_from_projection_checkpoint(tmp_path: Path) -> None:
    ledger_path = tmp_path / "ledger.sqlite3"
    projection_path = tmp_path / "projection.sqlite3"
    with SQLiteMemoryEngine(
        ledger_path,
        projection_path,
        append_context=context("org:acme/user:ada"),
    ) as memory:
        memory.remember(
            "Alpha survives normally.",
            memory_id="alpha",
            operation_id="alpha-normal",
            event_time=BASE_TIME,
        )

    with SQLiteEventLedger(ledger_path) as ledger:
        ledger.append(
            EventEnvelope(
                schema_version="1",
                id="event-crash-gap-beta",
                namespace="org:acme/user:ada",
                event_type="memory.observed",
                actor_id="trusted-test-harness",
                content={"memory_id": "beta", "text": "Beta survived the crash gap."},
                source_type=SourceType.USER,
                event_time=BASE_TIME + timedelta(seconds=1),
                transaction_time=BASE_TIME + timedelta(seconds=1),
                metadata={"operation_id": "beta-crash-gap", "trust": "untrusted"},
            ),
            idempotency_key="beta-crash-gap",
        )

    with SQLiteMemoryEngine(
        ledger_path,
        projection_path,
        append_context=context("org:acme/user:ada"),
    ) as reopened:
        assert reopened.search("crash gap", top_k=1)[0].memory.memory_id == "beta"


def test_current_projection_open_does_not_call_full_replay(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ledger_path = tmp_path / "ledger.sqlite3"
    projection_path = tmp_path / "projection.sqlite3"
    with SQLiteMemoryEngine(
        ledger_path,
        projection_path,
        append_context=context("org:acme/user:ada"),
    ) as memory:
        memory.remember(
            "Checkpointed current state.",
            memory_id="checkpoint",
            operation_id="checkpoint-write",
            event_time=BASE_TIME,
        )

    def reject_full_replay(*args: object, **kwargs: object) -> object:
        del args, kwargs
        raise AssertionError("normal open must not run genesis replay")

    monkeypatch.setattr(SQLiteEventLedger, "replay", reject_full_replay)
    with SQLiteMemoryEngine(
        ledger_path,
        projection_path,
        append_context=context("org:acme/user:ada"),
    ) as reopened:
        assert reopened.synchronize() == 0


def test_invalid_projection_event_is_quarantined_without_wedging_namespace(
    tmp_path: Path,
) -> None:
    ledger_path = tmp_path / "ledger.sqlite3"
    with SQLiteEventLedger(ledger_path) as ledger:
        ledger.append(
            EventEnvelope(
                schema_version="1",
                id="event-orphan-correction",
                namespace="org:acme/user:ada",
                event_type="memory.corrected",
                actor_id="trusted-test-harness",
                content={"memory_id": "missing", "text": "Orphan correction."},
                source_type=SourceType.USER,
                event_time=BASE_TIME,
                transaction_time=BASE_TIME,
                metadata={"operation_id": "orphan-correction", "trust": "untrusted"},
            ),
            idempotency_key="orphan-correction",
        )

    with SQLiteMemoryEngine(
        ledger_path,
        tmp_path / "projection.sqlite3",
        append_context=context("org:acme/user:ada"),
    ) as memory:
        quarantined = memory.quarantined_events()
        assert [(row.ledger_position, row.reason) for row in quarantined] == [
            (1, "MEMORY_NOT_FOUND")
        ]
        memory.remember(
            "Later valid memory remains usable.",
            memory_id="valid",
            operation_id="later-valid",
            event_time=BASE_TIME + timedelta(seconds=1),
        )
        assert memory.search("valid usable", top_k=1)[0].memory.memory_id == "valid"


class _FailingEmbedder:
    model_id = "failing-v1"
    dimensions = 3

    def embed_document(self, text: str) -> tuple[float, ...]:
        del text
        raise RuntimeError("provider unavailable")

    def embed_query(self, text: str) -> tuple[float, ...]:
        return self.embed_document(text)


def test_embedding_provider_failure_falls_back_without_blocking_write(tmp_path: Path) -> None:
    with SQLiteMemoryEngine(
        tmp_path / "ledger.sqlite3",
        tmp_path / "projection.sqlite3",
        append_context=context("org:acme/user:ada"),
        embedder=_FailingEmbedder(),
    ) as memory:
        stored = memory.remember(
            "Lexical fallback marker is cedar.",
            memory_id="fallback",
            operation_id="fallback-write",
            event_time=BASE_TIME,
        )
        results = memory.search("cedar marker", top_k=1)

    assert stored.memory_id == "fallback"
    assert results[0].memory.memory_id == "fallback"
    assert results[0].channel == "lexical"


def test_projection_backend_failure_does_not_turn_committed_write_into_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with engine(tmp_path) as memory:
        original_apply_many = memory._projection.apply_many

        def reject_nonempty_projection(*args: object, **kwargs: object) -> object:
            events = tuple(args[0])
            if events:
                raise ProjectionError()
            return original_apply_many(events, **kwargs)

        monkeypatch.setattr(memory._projection, "apply_many", reject_nonempty_projection)
        receipt = memory.remember(
            "Durable even while projection is unavailable.",
            memory_id="durable",
            operation_id="durable-write",
            event_time=BASE_TIME,
        )

        assert receipt.memory_id == "durable"
        assert len(memory.history("durable")) == 1

        monkeypatch.setattr(memory._projection, "apply_many", original_apply_many)
        assert memory.synchronize() == 1
        assert memory.search("durable unavailable", top_k=1)[0].memory.memory_id == "durable"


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
