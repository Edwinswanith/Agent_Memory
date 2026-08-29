from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest

from agent_context_engine import (
    AppendContext,
    IdentityScope,
    LedgerIntegrityError,
    MemoryTrust,
    PostgresEventLedger,
    PostgresMemoryEngine,
    SourceType,
    ToolCallingMemoryAdapter,
)

POSTGRES_DSN = os.environ.get("ACE_TEST_POSTGRES_DSN")

pytestmark = pytest.mark.skipif(
    not POSTGRES_DSN,
    reason="ACE_TEST_POSTGRES_DSN is required for the PostgreSQL integration test",
)


def _context(namespace: str) -> AppendContext:
    return AppendContext(
        scope=IdentityScope(namespace),
        actor_id="postgres-integration",
        source_type=SourceType.USER,
        trust=MemoryTrust.TRUSTED,
    )


def _engine(projection: Path, namespace: str) -> PostgresMemoryEngine:
    assert POSTGRES_DSN is not None
    return PostgresMemoryEngine(
        POSTGRES_DSN,
        projection,
        append_context=_context(namespace),
    )


def test_postgres_memory_is_shared_across_engines_and_tool_adapter(tmp_path: Path) -> None:
    namespace = f"integration:shared:{uuid4()}"
    first = _engine(tmp_path / "first.sqlite3", namespace)
    second = _engine(tmp_path / "second.sqlite3", namespace)
    try:
        created = first.remember(
            "Atlas deploys only after security approval.",
            memory_id="atlas-release-gate",
            operation_id="shared-write-1",
        )
        result = ToolCallingMemoryAdapter(second).execute(
            "memory_search",
            {"query": "Atlas security approval", "top_k": 1},
        )
    finally:
        first.close()
        second.close()

    assert created.memory_id == "atlas-release-gate"
    assert "atlas-release-gate" in result


def test_postgres_memory_rebuilds_projection_without_losing_canonical_state(
    tmp_path: Path,
) -> None:
    namespace = f"integration:recovery:{uuid4()}"
    original_projection = tmp_path / "original.sqlite3"
    original = _engine(original_projection, namespace)
    original.remember(
        "Ada avoids peanuts.",
        memory_id="diet",
        operation_id="recovery-write-1",
    )
    original.close()
    original_projection.unlink()

    rebuilt = _engine(tmp_path / "rebuilt.sqlite3", namespace)
    try:
        results = rebuilt.search("peanuts", top_k=1)
        assert rebuilt.verify() is True
    finally:
        rebuilt.close()

    assert results[0].memory.memory_id == "diet"


def test_postgres_memory_serializes_concurrent_same_tenant_appends(tmp_path: Path) -> None:
    namespace = f"integration:concurrent:{uuid4()}"
    first = _engine(tmp_path / "concurrent-first.sqlite3", namespace)
    second = _engine(tmp_path / "concurrent-second.sqlite3", namespace)
    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = (
                executor.submit(
                    first.remember,
                    "Atlas region is eu-west-1.",
                    memory_id="atlas-region",
                    operation_id="concurrent-write-1",
                ),
                executor.submit(
                    second.remember,
                    "Atlas owner is Ada.",
                    memory_id="atlas-owner",
                    operation_id="concurrent-write-2",
                ),
            )
            records = tuple(future.result() for future in futures)

        assert first.verify() is True
        assert [event.position for event in first.verified_events()] == [1, 2]
    finally:
        first.close()
        second.close()

    assert {record.memory_id for record in records} == {"atlas-owner", "atlas-region"}


def test_postgres_memory_uses_verified_suffix_after_initial_sync(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    namespace = f"integration:suffix:{uuid4()}"
    engine = _engine(tmp_path / "suffix.sqlite3", namespace)
    try:
        engine.remember(
            "Atlas region is eu-west-1.",
            memory_id="atlas-region",
            operation_id="suffix-write-1",
        )

        def reject_full_replay(*_: object, **__: object) -> object:
            raise AssertionError("trusted append and projection catch-up must not replay genesis")

        monkeypatch.setattr(PostgresEventLedger, "_verified_events", reject_full_replay)
        engine.remember(
            "Atlas owner is Ada.",
            memory_id="atlas-owner",
            operation_id="suffix-write-2",
        )
        results = engine.search("Atlas owner", top_k=2)
    finally:
        engine.close()

    assert {result.memory.memory_id for result in results} >= {"atlas-owner"}


def test_postgres_memory_keeps_tenants_isolated(tmp_path: Path) -> None:
    token = uuid4()
    tenant_a = _engine(tmp_path / "tenant-a.sqlite3", f"integration:tenant-a:{token}")
    tenant_b = _engine(tmp_path / "tenant-b.sqlite3", f"integration:tenant-b:{token}")
    try:
        tenant_a.remember(
            "Tenant A secret launch code is Kestrel.",
            memory_id="launch-code",
            operation_id="tenant-a-write-1",
        )
        assert tenant_b.search("Kestrel launch code", top_k=5) == ()
        assert tenant_b.verified_events() == ()
    finally:
        tenant_a.close()
        tenant_b.close()


def test_postgres_ledger_detects_persisted_hash_tampering() -> None:
    assert POSTGRES_DSN is not None
    namespace = f"integration:tamper:{uuid4()}"
    ledger = PostgresEventLedger(POSTGRES_DSN)
    engine = PostgresMemoryEngine(
        POSTGRES_DSN,
        ":memory:",
        append_context=_context(namespace),
    )
    try:
        engine.remember(
            "Immutable evidence.",
            memory_id="evidence",
            operation_id="tamper-write-1",
        )
        import psycopg

        with psycopg.connect(POSTGRES_DSN) as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE agent_context_ledger_events
                SET event_hash = %s
                WHERE namespace = %s AND epoch_id = %s AND position = 1
                """,
                ("f" * 64, namespace, ledger.epoch_id),
            )

        with pytest.raises(LedgerIntegrityError):
            ledger.verify(namespace=namespace)
    finally:
        engine.close()
        ledger.close()
