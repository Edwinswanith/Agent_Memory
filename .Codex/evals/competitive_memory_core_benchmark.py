"""Reproducible local core-memory microbenchmark.

This intentionally measures storage/retrieval primitives without an LLM.  Run each
adapter inside the competitor's pinned environment so dependency versions remain
isolated.  It is not a substitute for LoCoMo or LongMemEval.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import re
import sqlite3
import statistics
import tempfile
import time
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

DIMENSIONS = 256
TARGET_COUNT = 12
CORPUS_SIZE = 200
SEARCH_REPETITIONS = 5
TENANT_A = "benchmark-user-a"
TENANT_B = "benchmark-user-b"


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, math.ceil(len(ordered) * fraction) - 1)
    return ordered[index]


def latency_summary(values: list[float]) -> dict[str, float]:
    return {
        "median_ms": round(statistics.median(values) * 1000, 3),
        "p95_ms": round(percentile(values, 0.95) * 1000, 3),
        "total_ms": round(sum(values) * 1000, 3),
    }


def tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def hash_embedding(text: str) -> list[float]:
    vector = [0.0] * DIMENSIONS
    for token in tokenize(text):
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        bucket = int.from_bytes(digest, "big") % DIMENSIONS
        vector[bucket] += 1.0
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


def corpus() -> list[dict[str, str]]:
    records = []
    for index in range(TARGET_COUNT):
        records.append(
            {
                "key": f"target-{index:02d}",
                "text": (
                    f"Project codeword target{index:02d} is value{index:02d}. "
                    f"Use value{index:02d} for target{index:02d} requests."
                ),
            }
        )
    for index in range(CORPUS_SIZE - TARGET_COUNT):
        records.append(
            {
                "key": f"distractor-{index:03d}",
                "text": (
                    f"Routine log distractor{index:03d} records metric{index:03d} "
                    "for an unrelated service check."
                ),
            }
        )
    return records


def queries() -> list[tuple[str, str]]:
    return [
        (f"What value belongs to project codeword target{index:02d}?", f"value{index:02d}")
        for index in range(TARGET_COUNT)
    ]


def retrieval_scores(result_sets: list[list[str]]) -> dict[str, float]:
    expected = [expected for _, expected in queries()]
    top1 = sum(
        bool(rows) and token in rows[0] for token, rows in zip(expected, result_sets, strict=True)
    )
    top5 = sum(
        any(token in row for row in rows[:5])
        for token, rows in zip(expected, result_sets, strict=True)
    )
    return {
        "top1_recall": round(top1 / TARGET_COUNT, 4),
        "top5_recall": round(top5 / TARGET_COUNT, 4),
    }


def benchmark_ours() -> dict[str, Any]:
    from agent_context_engine import (
        AppendContext,
        IdentityScope,
        LedgerIntegrityError,
        MemoryTrust,
        SourceType,
        SQLiteMemoryEngine,
    )

    started = datetime(2026, 8, 24, tzinfo=UTC)
    write_latencies: list[float] = []
    with tempfile.TemporaryDirectory(prefix="agent-memory-bench-") as directory:
        database = Path(directory) / "ledger.sqlite3"
        projection = Path(directory) / "projection.sqlite3"
        context_a = AppendContext(
            scope=IdentityScope(TENANT_A),
            actor_id="competitive-benchmark",
            source_type=SourceType.TOOL,
            trust=MemoryTrust.UNTRUSTED,
        )
        context_b = AppendContext(
            scope=IdentityScope(TENANT_B),
            actor_id="competitive-benchmark",
            source_type=SourceType.TOOL,
            trust=MemoryTrust.UNTRUSTED,
        )
        with SQLiteMemoryEngine(
            database,
            projection,
            append_context=context_a,
        ) as memory:
            for index, record in enumerate(corpus()):
                before = time.perf_counter()
                memory.remember(
                    record["text"],
                    memory_id=record["key"],
                    operation_id=f"delivery-{index:04d}",
                    event_time=started + timedelta(seconds=index),
                )
                write_latencies.append(time.perf_counter() - before)

            with SQLiteMemoryEngine(
                database,
                projection,
                append_context=context_b,
            ) as tenant_b_memory:
                tenant_b_memory.remember(
                    "Tenant B secret is violet-otter.",
                    memory_id="secret",
                    operation_id="tenant-b-delivery",
                    event_time=started,
                )

            result_sets: list[list[str]] = []
            search_latencies: list[float] = []
            memory.search(queries()[0][0], top_k=5)
            for query, _ in queries():
                first_rows: list[str] = []
                for repetition in range(SEARCH_REPETITIONS):
                    before = time.perf_counter()
                    rows = memory.search(query, top_k=5)
                    search_latencies.append(time.perf_counter() - before)
                    if repetition == 0:
                        first_rows = [row.memory.text for row in rows]
                result_sets.append(first_rows)

            leak_rows = memory.search("violet otter tenant secret", top_k=20)
            tenant_leaks = sum("violet-otter" in row.memory.text for row in leak_rows)

            replay_latencies = []
            for _ in range(20):
                before = time.perf_counter()
                memory.history("target-00")
                replay_latencies.append(time.perf_counter() - before)

            memory.remember(
                "Preferred deploy window is morning.",
                memory_id="deploy-window",
                operation_id="deploy-window-observed",
                event_time=started + timedelta(hours=1),
            )
            memory.correct(
                "deploy-window",
                "Preferred deploy window is evening.",
                operation_id="deploy-window-corrected",
                event_time=started + timedelta(hours=2),
            )
            correction_rows = memory.search("preferred deploy window", top_k=5)
            correction_text = " ".join(row.memory.text for row in correction_rows)

        tamper_database = Path(directory) / "tamper.sqlite3"
        tamper_projection = Path(directory) / "tamper-projection.sqlite3"
        with SQLiteMemoryEngine(
            tamper_database,
            tamper_projection,
            append_context=context_a,
        ) as tamper_memory:
            target = tamper_memory.remember(
                "original",
                memory_id="tamper-target",
                operation_id="tamper-delivery",
                event_time=started,
            )
            with sqlite3.connect(tamper_database) as connection:
                connection.execute(
                    "UPDATE ledger_events SET canonical_bytes = ? WHERE event_id = ?",
                    (b"{}", target.source_event_id),
                )
            tamper_detected = False
            try:
                tamper_memory.verify()
            except LedgerIntegrityError:
                tamper_detected = True

    return {
        "system": "Agent Memory ledger-backed FTS5",
        "adapter": "immutable SQLite ledger + latest-state projection + FTS5",
        "corpus_size": CORPUS_SIZE,
        "write": latency_summary(write_latencies),
        "write_growth_last20_over_first20": round(
            statistics.median(write_latencies[-20:]) / statistics.median(write_latencies[:20]),
            2,
        ),
        "verified_history": latency_summary(replay_latencies),
        "search": latency_summary(search_latencies),
        "retrieval": retrieval_scores(result_sets),
        "namespace_leaks": tenant_leaks,
        "tamper_detected": tamper_detected,
        "correction_resolution": {
            "new_value_present": "evening" in correction_text,
            "old_value_present": "morning" in correction_text,
        },
        "notes": (
            "Writes include ledger fsync and synchronous projection; search is lexical FTS5. "
            "Verified history remains a separate full genesis audit path."
        ),
    }


class HashEmbedder:
    def embed(self, text: str, memory_action: str | None = None) -> list[float]:
        del memory_action
        return hash_embedding(text)

    def embed_batch(self, texts: list[str], memory_action: str | None = None) -> list[list[float]]:
        del memory_action
        return [hash_embedding(text) for text in texts]


class NoopLlm:
    def generate_response(self, *args: Any, **kwargs: Any) -> str:
        del args, kwargs
        return "{}"


def benchmark_mem0() -> dict[str, Any]:
    from mem0 import Memory

    write_latencies: list[float] = []
    search_latencies: list[float] = []
    result_sets: list[list[str]] = []
    with tempfile.TemporaryDirectory(prefix="mem0-bench-") as directory, ExitStack() as stack:
        stack.enter_context(
            patch("mem0.utils.factory.EmbedderFactory.create", return_value=HashEmbedder())
        )
        stack.enter_context(patch("mem0.utils.factory.LlmFactory.create", return_value=NoopLlm()))
        stack.enter_context(patch("mem0.memory.main.capture_event"))
        memory = Memory.from_config(
            {
                "vector_store": {
                    "provider": "qdrant",
                    "config": {
                        "collection_name": "competitive-memory",
                        "embedding_model_dims": DIMENSIONS,
                        "path": str(Path(directory) / "qdrant"),
                    },
                },
                "embedder": {"provider": "openai", "config": {"embedding_dims": DIMENSIONS}},
                "llm": {"provider": "openai", "config": {}},
                "history_db_path": str(Path(directory) / "history.sqlite3"),
            }
        )

        for record in corpus():
            before = time.perf_counter()
            memory.add(record["text"], user_id=TENANT_A, infer=False)
            write_latencies.append(time.perf_counter() - before)
        memory.add("Tenant B secret is violet-otter.", user_id=TENANT_B, infer=False)

        memory.search(queries()[0][0], filters={"user_id": TENANT_A}, top_k=5, threshold=0.0)
        for query, _ in queries():
            first_rows: list[str] = []
            for repetition in range(SEARCH_REPETITIONS):
                before = time.perf_counter()
                response = memory.search(
                    query,
                    filters={"user_id": TENANT_A},
                    top_k=5,
                    threshold=0.0,
                )
                search_latencies.append(time.perf_counter() - before)
                if repetition == 0:
                    first_rows = [row["memory"] for row in response["results"]]
            result_sets.append(first_rows)

        leak_response = memory.search(
            "violet otter tenant secret",
            filters={"user_id": TENANT_A},
            top_k=20,
            threshold=0.0,
        )
        leaks = sum("violet-otter" in row["memory"] for row in leak_response["results"])

        old = memory.add("Preferred deploy window is morning.", user_id=TENANT_A, infer=False)
        correction_id = old["results"][0]["id"]
        memory.update(correction_id, "Preferred deploy window is evening.")
        correction = memory.search(
            "preferred deploy window",
            filters={"user_id": TENANT_A},
            top_k=5,
            threshold=0.0,
        )
        correction_text = " ".join(row["memory"] for row in correction["results"])

    return {
        "system": "Mem0 OSS",
        "adapter": "Memory infer=False + local Qdrant + shared deterministic embedder",
        "corpus_size": CORPUS_SIZE,
        "write": latency_summary(write_latencies),
        "search": latency_summary(search_latencies),
        "retrieval": retrieval_scores(result_sets),
        "namespace_leaks": leaks,
        "tamper_detected": False,
        "correction_resolution": {
            "new_value_present": "evening" in correction_text,
            "old_value_present": "morning" in correction_text,
        },
        "notes": "LLM fact extraction was disabled to isolate Mem0 storage and retrieval.",
    }


def benchmark_langgraph() -> dict[str, Any]:
    from langgraph.store.memory import InMemoryStore

    store = InMemoryStore(
        index={
            "dims": DIMENSIONS,
            "embed": lambda texts: [hash_embedding(text) for text in texts],
            "fields": ["text"],
        }
    )
    write_latencies: list[float] = []
    for record in corpus():
        before = time.perf_counter()
        store.put(("users", TENANT_A), record["key"], {"text": record["text"]})
        write_latencies.append(time.perf_counter() - before)
    store.put(
        ("users", TENANT_B),
        "secret",
        {"text": "Tenant B secret is violet-otter."},
    )

    result_sets: list[list[str]] = []
    search_latencies: list[float] = []
    store.search(("users", TENANT_A), query=queries()[0][0], limit=5)
    for query, _ in queries():
        first_rows: list[str] = []
        for repetition in range(SEARCH_REPETITIONS):
            before = time.perf_counter()
            rows = store.search(("users", TENANT_A), query=query, limit=5)
            search_latencies.append(time.perf_counter() - before)
            if repetition == 0:
                first_rows = [row.value["text"] for row in rows]
        result_sets.append(first_rows)

    leak_rows = store.search(("users", TENANT_A), query="violet otter tenant secret", limit=20)
    leaks = sum("violet-otter" in row.value["text"] for row in leak_rows)
    store.put(
        ("users", TENANT_A),
        "deploy-window",
        {"text": "Preferred deploy window is morning."},
    )
    store.put(
        ("users", TENANT_A),
        "deploy-window",
        {"text": "Preferred deploy window is evening."},
    )
    correction_rows = store.search(("users", TENANT_A), query="preferred deploy window", limit=5)
    correction_text = " ".join(row.value["text"] for row in correction_rows)

    return {
        "system": "LangGraph InMemoryStore",
        "adapter": "indexed InMemoryStore + shared deterministic embedder",
        "corpus_size": CORPUS_SIZE,
        "write": latency_summary(write_latencies),
        "search": latency_summary(search_latencies),
        "retrieval": retrieval_scores(result_sets),
        "namespace_leaks": leaks,
        "tamper_detected": False,
        "correction_resolution": {
            "new_value_present": "evening" in correction_text,
            "old_value_present": "morning" in correction_text,
        },
        "notes": "This in-memory store is intentionally non-durable.",
    }


async def benchmark_cognee_async() -> dict[str, Any]:
    from cognee.api.v1.recall.recall import _search_session
    from cognee.infrastructure.databases.cache.fscache.FsCacheAdapter import FSCacheAdapter
    from cognee.infrastructure.session.session_manager import SessionManager

    write_latencies: list[float] = []
    search_latencies: list[float] = []
    result_sets: list[list[str]] = []
    with tempfile.TemporaryDirectory(prefix="cognee-bench-") as directory:
        with patch(
            "cognee.infrastructure.databases.cache.fscache.FsCacheAdapter.get_storage_config",
            return_value={"data_root_directory": directory},
        ):
            adapter = FSCacheAdapter()
        manager = SessionManager(cache_engine=adapter)
        with (
            patch(
                "cognee.infrastructure.session.session_manager.index_session_qa",
                new_callable=AsyncMock,
            ),
            patch(
                "cognee.infrastructure.session.session_manager.record_session_activity",
                new_callable=AsyncMock,
            ),
            patch(
                "cognee.infrastructure.session.get_session_manager.get_session_manager",
                return_value=manager,
            ),
            patch(
                "cognee.api.v1.recall.recall._resolve_user_id",
                new_callable=AsyncMock,
                return_value=TENANT_A,
            ),
            patch(
                "cognee.api.v1.recall.recall._resolve_session_cache_user_id",
                new_callable=AsyncMock,
                side_effect=lambda session_id, caller_user_id: caller_user_id,
            ),
        ):
            for record in corpus():
                before = time.perf_counter()
                await manager.add_qa(
                    user_id=TENANT_A,
                    session_id="benchmark",
                    question="",
                    context="",
                    answer=record["text"],
                )
                write_latencies.append(time.perf_counter() - before)
            await manager.add_qa(
                user_id=TENANT_B,
                session_id="benchmark",
                question="",
                context="",
                answer="Tenant B secret is violet-otter.",
            )

            await _search_session(queries()[0][0], "benchmark", top_k=5, user=TENANT_A)
            for query, _ in queries():
                first_rows: list[str] = []
                for repetition in range(SEARCH_REPETITIONS):
                    before = time.perf_counter()
                    rows = await _search_session(query, "benchmark", top_k=5, user=TENANT_A)
                    search_latencies.append(time.perf_counter() - before)
                    if repetition == 0:
                        first_rows = [row.answer for row in rows]
                result_sets.append(first_rows)

            leak_rows = await _search_session(
                "violet otter tenant secret", "benchmark", top_k=20, user=TENANT_A
            )
            leaks = sum("violet-otter" in row.answer for row in leak_rows)

            correction_id = await manager.add_qa(
                user_id=TENANT_A,
                session_id="benchmark",
                question="",
                context="",
                answer="Preferred deploy window is morning.",
            )
            await manager.update_qa(
                user_id=TENANT_A,
                session_id="benchmark",
                qa_id=correction_id,
                answer="Preferred deploy window is evening.",
            )
            correction_rows = await _search_session(
                "preferred deploy window", "benchmark", top_k=5, user=TENANT_A
            )
            correction_text = " ".join(row.answer for row in correction_rows)
        adapter.cache.close()

    return {
        "system": "Cognee session memory",
        "adapter": "SessionManager + FSCache + native token-overlap recall",
        "corpus_size": CORPUS_SIZE,
        "write": latency_summary(write_latencies),
        "search": latency_summary(search_latencies),
        "retrieval": retrieval_scores(result_sets),
        "namespace_leaks": leaks,
        "tamper_detected": False,
        "correction_resolution": {
            "new_value_present": "evening" in correction_text,
            "old_value_present": "morning" in correction_text,
        },
        "notes": (
            "Vector indexing and automatic LLM feedback were disabled; session recall is lexical."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("system", choices=("ours", "mem0", "langgraph", "cognee"))
    args = parser.parse_args()

    if args.system == "ours":
        result = benchmark_ours()
    elif args.system == "mem0":
        result = benchmark_mem0()
    elif args.system == "langgraph":
        result = benchmark_langgraph()
    else:
        result = asyncio.run(benchmark_cognee_async())
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
