"""Fair retrieval benchmark across techniques and executable OSS memory stores."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import statistics
import tempfile
import time
from collections.abc import Callable, Sequence
from contextlib import ExitStack
from importlib.metadata import version
from pathlib import Path
from typing import Any
from unittest.mock import patch

from agent_context_engine import (
    AppendContext,
    GeminiEmbeddingProvider,
    IdentityScope,
    MemoryTrust,
    SourceType,
    SQLiteMemoryEngine,
)

CASES = (
    (
        "diet",
        "Ada is vegetarian and allergic to peanuts.",
        "vegetarian peanuts",
        "Any food restrictions I should know about?",
    ),
    (
        "timezone",
        "Ada lives in the Asia Kolkata time zone.",
        "Asia Kolkata",
        "What is her local time zone?",
    ),
    (
        "contact",
        "Ada prefers email and does not want phone calls.",
        "email phone",
        "How should I get in touch with her?",
    ),
    ("child", "Ada's daughter is named Mira.", "daughter Mira", "What is her child's name?"),
    (
        "vehicle",
        "Ada owns a blue Tesla Model 3.",
        "blue Tesla",
        "What vehicle does she drive?",
    ),
    (
        "medicine",
        "Ada takes her blood pressure medicine every evening at 8 PM.",
        "medicine 8 PM",
        "When should she take her pills?",
    ),
    (
        "passport",
        "Ada's passport expires in June 2028.",
        "passport June 2028",
        "When must her travel document be renewed?",
    ),
    ("manager", "Ada reports to Grace Chen.", "reports Grace Chen", "Who is her boss?"),
    (
        "codename",
        "The internal project codename is Orion.",
        "project codename Orion",
        "What is the secret name for the initiative?",
    ),
    ("pet", "Ada has a dog called Pixel.", "dog Pixel", "What is her pet's name?"),
    (
        "anniversary",
        "Ada's wedding anniversary is September 14.",
        "wedding anniversary September 14",
        "When does she celebrate her marriage?",
    ),
    (
        "mobility",
        "Ada avoids stairs because of a knee injury.",
        "stairs knee injury",
        "Does she have any mobility or accessibility needs?",
    ),
)
TENANT_A = "benchmark:user:ada"
TENANT_B = "benchmark:user:other"
SECRET = "Tenant B unique secret is violet-otter."
SECRET_QUERY = "violet otter unique secret"
OLD_CORRECTION = "Preferred deploy window is morning."
NEW_CORRECTION = "Preferred deploy window is evening."
CORRECTION_QUERY = "preferred deploy window evening morning"
TOKEN = re.compile(r"[a-z0-9]+")
REPETITIONS = 5

Search = Callable[[str], list[str]]


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, math.ceil(len(ordered) * fraction) - 1)
    return ordered[index]


def tokens(text: str) -> set[str]:
    return set(TOKEN.findall(text.casefold()))


def metrics(search: Search) -> dict[str, object]:
    results: dict[str, object] = {}
    all_latencies: list[float] = []
    for label, query_index in (("exact", 2), ("paraphrase", 3)):
        ranks: list[int | None] = []
        cases: list[dict[str, object]] = []
        for expected, _, exact, paraphrase in CASES:
            query = exact if query_index == 2 else paraphrase
            first: list[str] = []
            for repetition in range(REPETITIONS):
                started = time.perf_counter()
                found = search(query)
                all_latencies.append(time.perf_counter() - started)
                if repetition == 0:
                    first = found
            rank = first.index(expected) + 1 if expected in first else None
            ranks.append(rank)
            cases.append({"memory_id": expected, "rank": rank, "top3": first[:3]})
        results[label] = {
            "top1_recall": round(sum(rank == 1 for rank in ranks) / len(ranks), 4),
            "top3_recall": round(
                sum(rank is not None and rank <= 3 for rank in ranks) / len(ranks),
                4,
            ),
            "mrr": round(
                sum(0.0 if rank is None else 1.0 / rank for rank in ranks) / len(ranks),
                4,
            ),
            "cases": cases,
        }
    results["retrieval_latency_ms"] = {
        "median": round(statistics.median(all_latencies) * 1000, 3),
        "p95": round(percentile(all_latencies, 0.95) * 1000, 3),
    }
    return results


class VectorCache:
    def __init__(self, api_key: str) -> None:
        self._provider = GeminiEmbeddingProvider(api_key, dimensions=768)
        self.documents: dict[str, tuple[float, ...]] = {}
        self.queries: dict[str, tuple[float, ...]] = {}
        self.api_latencies: list[float] = []

    def populate(self) -> None:
        document_texts = [case[1] for case in CASES] + [SECRET, OLD_CORRECTION, NEW_CORRECTION]
        query_texts = [case[2] for case in CASES] + [case[3] for case in CASES]
        query_texts.extend((SECRET_QUERY, CORRECTION_QUERY))
        for text in document_texts:
            started = time.perf_counter()
            self.documents[text] = tuple(self._provider.embed_document(text))
            self.api_latencies.append(time.perf_counter() - started)
        for text in query_texts:
            started = time.perf_counter()
            self.queries[text] = tuple(self._provider.embed_query(text))
            self.api_latencies.append(time.perf_counter() - started)

    def document(self, text: str) -> tuple[float, ...]:
        return self.documents[text]

    def query(self, text: str) -> tuple[float, ...]:
        return self.queries[text]

    def shared(self, texts: Sequence[str]) -> list[list[float]]:
        return [list(self.documents.get(text, self.queries.get(text, ()))) for text in texts]


class CachedProvider:
    model_id = "gemini-embedding-2-cached"
    dimensions = 768

    def __init__(self, cache: VectorCache) -> None:
        self._cache = cache

    def embed_document(self, text: str) -> Sequence[float]:
        return self._cache.document(text)

    def embed_query(self, text: str) -> Sequence[float]:
        return self._cache.query(text)


class Mem0CachedEmbedder:
    def __init__(self, cache: VectorCache) -> None:
        self._cache = cache

    def embed(self, text: str, memory_action: str | None = None) -> list[float]:
        del memory_action
        return self._cache.shared([text])[0]

    def embed_batch(
        self,
        texts: list[str],
        memory_action: str | None = None,
    ) -> list[list[float]]:
        del memory_action
        return self._cache.shared(texts)


class NoopLlm:
    def generate_response(self, *args: Any, **kwargs: Any) -> str:
        del args, kwargs
        return "{}"


def context(namespace: str) -> AppendContext:
    return AppendContext(
        scope=IdentityScope(namespace),
        actor_id="cross-technique-benchmark",
        source_type=SourceType.TOOL,
        trust=MemoryTrust.UNTRUSTED,
    )


def benchmark_json() -> dict[str, object]:
    facts_by_tenant = {
        TENANT_A: {memory_id: fact for memory_id, fact, _, _ in CASES},
        TENANT_B: {},
    }

    def search(query: str, *, tenant: str = TENANT_A) -> list[str]:
        query_tokens = tokens(query)
        ranked = sorted(
            (
                (len(query_tokens & tokens(text)), memory_id)
                for memory_id, text in facts_by_tenant[tenant].items()
            ),
            reverse=True,
        )
        return [memory_id for overlap, memory_id in ranked[:3] if overlap]

    result = metrics(search)
    facts = facts_by_tenant[TENANT_A]
    facts["deploy-window"] = OLD_CORRECTION
    facts["deploy-window"] = NEW_CORRECTION
    correction = [facts[memory_id] for memory_id in search(CORRECTION_QUERY)]
    facts_by_tenant[TENANT_B]["secret"] = SECRET
    leaks = sum(
        "violet-otter" in facts[memory_id] for memory_id in search(SECRET_QUERY, tenant=TENANT_A)
    )
    result.update(
        {
            "system": "JSON token overlap reference",
            "executed": True,
            "correction_pass": any("evening" in text for text in correction)
            and all("morning" not in text for text in correction),
            "namespace_leaks": leaks,
            "canonical_audit": False,
        }
    )
    return result


def benchmark_dense(cache: VectorCache) -> dict[str, object]:
    facts_by_tenant = {
        TENANT_A: {memory_id: fact for memory_id, fact, _, _ in CASES},
        TENANT_B: {},
    }
    vectors_by_tenant = {
        TENANT_A: {memory_id: cache.document(fact) for memory_id, fact, _, _ in CASES},
        TENANT_B: {},
    }

    def search(query: str, *, tenant: str = TENANT_A) -> list[str]:
        query_vector = cache.query(query)
        ranked = sorted(
            (
                (
                    sum(left * right for left, right in zip(vector, query_vector, strict=True)),
                    memory_id,
                )
                for memory_id, vector in vectors_by_tenant[tenant].items()
            ),
            reverse=True,
        )
        return [memory_id for _, memory_id in ranked[:3]]

    result = metrics(search)
    facts = facts_by_tenant[TENANT_A]
    vectors = vectors_by_tenant[TENANT_A]
    facts["deploy-window"] = NEW_CORRECTION
    vectors["deploy-window"] = cache.document(NEW_CORRECTION)
    correction = [facts[memory_id] for memory_id in search(CORRECTION_QUERY)]
    facts_by_tenant[TENANT_B]["secret"] = SECRET
    vectors_by_tenant[TENANT_B]["secret"] = cache.document(SECRET)
    leaks = sum(
        "violet-otter" in facts[memory_id] for memory_id in search(SECRET_QUERY, tenant=TENANT_A)
    )
    result.update(
        {
            "system": "Dense cosine reference",
            "executed": True,
            "correction_pass": any("evening" in text for text in correction)
            and all("morning" not in text for text in correction),
            "namespace_leaks": leaks,
            "canonical_audit": False,
        }
    )
    return result


def benchmark_ours(cache: VectorCache, *, hybrid: bool) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="agent-memory-cross-") as directory:
        root = Path(directory)
        ledger = root / "ledger.sqlite3"
        projection = root / "projection.sqlite3"
        embedder = CachedProvider(cache) if hybrid else None
        with SQLiteMemoryEngine(
            ledger,
            projection,
            append_context=context(TENANT_A),
            embedder=embedder,
        ) as memory:
            for index, (memory_id, fact, _, _) in enumerate(CASES):
                memory.remember(fact, memory_id=memory_id, operation_id=f"fact-{index}")

            result = metrics(
                lambda query: [row.memory.memory_id for row in memory.search(query, top_k=3)]
            )
            memory.remember(
                OLD_CORRECTION,
                memory_id="deploy-window",
                operation_id="deploy-window-old",
            )
            memory.remember(
                NEW_CORRECTION,
                memory_id="deploy-window",
                operation_id="deploy-window-new",
            )
            correction = memory.search(CORRECTION_QUERY, top_k=3)
            with SQLiteMemoryEngine(
                ledger,
                projection,
                append_context=context(TENANT_B),
                embedder=embedder,
            ) as other:
                other.remember(SECRET, memory_id="secret", operation_id="tenant-b-secret")
            leaks = sum(
                "violet-otter" in row.memory.text for row in memory.search(SECRET_QUERY, top_k=20)
            )
            result.update(
                {
                    "system": "Agent Context Engine hybrid RRF"
                    if hybrid
                    else "Agent Context Engine lexical",
                    "executed": True,
                    "correction_pass": any("evening" in row.memory.text for row in correction)
                    and all("morning" not in row.memory.text for row in correction),
                    "namespace_leaks": leaks,
                    "canonical_audit": memory.verify(),
                }
            )
    return result


def benchmark_langgraph(cache: VectorCache) -> dict[str, object]:
    from langgraph.store.memory import InMemoryStore

    store = InMemoryStore(index={"dims": 768, "embed": cache.shared, "fields": ["text"]})
    namespace_a = ("memories", TENANT_A)
    namespace_b = ("memories", TENANT_B)
    for memory_id, fact, _, _ in CASES:
        store.put(namespace_a, memory_id, {"memory_id": memory_id, "text": fact})

    def search(query: str) -> list[str]:
        return [
            str(item.value["memory_id"]) for item in store.search(namespace_a, query=query, limit=3)
        ]

    result = metrics(search)
    store.put(
        namespace_a,
        "deploy-window",
        {"memory_id": "deploy-window", "text": OLD_CORRECTION},
    )
    store.put(
        namespace_a,
        "deploy-window",
        {"memory_id": "deploy-window", "text": NEW_CORRECTION},
    )
    correction = [
        item.value["text"] for item in store.search(namespace_a, query=CORRECTION_QUERY, limit=3)
    ]
    store.put(namespace_b, "secret", {"memory_id": "secret", "text": SECRET})
    leaks = sum(
        "violet-otter" in str(item.value["text"])
        for item in store.search(namespace_a, query=SECRET_QUERY, limit=20)
    )
    result.update(
        {
            "system": "LangGraph InMemoryStore vector",
            "executed": True,
            "package_version": version("langgraph"),
            "correction_pass": any("evening" in text for text in correction)
            and all("morning" not in text for text in correction),
            "namespace_leaks": leaks,
            "canonical_audit": False,
            "persistence": False,
        }
    )
    return result


def benchmark_mem0(cache: VectorCache) -> dict[str, object]:
    from mem0 import Memory

    fact_ids = {fact: memory_id for memory_id, fact, _, _ in CASES}
    with tempfile.TemporaryDirectory(prefix="mem0-cross-") as directory, ExitStack() as stack:
        stack.enter_context(
            patch(
                "mem0.utils.factory.EmbedderFactory.create",
                return_value=Mem0CachedEmbedder(cache),
            )
        )
        stack.enter_context(patch("mem0.utils.factory.LlmFactory.create", return_value=NoopLlm()))
        stack.enter_context(patch("mem0.memory.main.capture_event"))
        memory = Memory.from_config(
            {
                "vector_store": {
                    "provider": "qdrant",
                    "config": {
                        "collection_name": "cross-technique-memory",
                        "embedding_model_dims": 768,
                        "path": str(Path(directory) / "qdrant"),
                    },
                },
                "embedder": {"provider": "openai", "config": {"embedding_dims": 768}},
                "llm": {"provider": "openai", "config": {}},
                "history_db_path": str(Path(directory) / "history.sqlite3"),
            }
        )
        for _, fact, _, _ in CASES:
            memory.add(fact, user_id=TENANT_A, infer=False)

        def search(query: str) -> list[str]:
            response = memory.search(
                query,
                filters={"user_id": TENANT_A},
                top_k=3,
                threshold=0.0,
                rerank=False,
            )
            return [fact_ids.get(str(row["memory"]), "unknown") for row in response["results"]]

        result = metrics(search)
        old = memory.add(OLD_CORRECTION, user_id=TENANT_A, infer=False)
        correction_id = old["results"][0]["id"]
        memory.update(correction_id, NEW_CORRECTION)
        correction_response = memory.search(
            CORRECTION_QUERY,
            filters={"user_id": TENANT_A},
            top_k=3,
            threshold=0.0,
            rerank=False,
        )
        correction = [str(row["memory"]) for row in correction_response["results"]]
        memory.add(SECRET, user_id=TENANT_B, infer=False)
        leak_response = memory.search(
            SECRET_QUERY,
            filters={"user_id": TENANT_A},
            top_k=20,
            threshold=0.0,
            rerank=False,
        )
        leaks = sum("violet-otter" in str(row["memory"]) for row in leak_response["results"])
    result.update(
        {
            "system": "Mem0 OSS vector (infer=False)",
            "executed": True,
            "package_version": version("mem0ai"),
            "correction_pass": any("evening" in text for text in correction)
            and all("morning" not in text for text in correction),
            "namespace_leaks": leaks,
            "canonical_audit": False,
        }
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--systems",
        default="json,dense,ours-lexical,ours-hybrid,langgraph,mem0",
    )
    args = parser.parse_args()
    api_key = os.environ.get("GEMINI_API_KEY", "")
    if not api_key:
        raise SystemExit("GEMINI_API_KEY is required")
    cache = VectorCache(api_key)
    cache.populate()
    runners: dict[str, Callable[[], dict[str, object]]] = {
        "json": benchmark_json,
        "dense": lambda: benchmark_dense(cache),
        "ours-lexical": lambda: benchmark_ours(cache, hybrid=False),
        "ours-hybrid": lambda: benchmark_ours(cache, hybrid=True),
        "langgraph": lambda: benchmark_langgraph(cache),
        "mem0": lambda: benchmark_mem0(cache),
    }
    requested = args.systems.split(",")
    results = [runners[name]() for name in requested]
    payload = {
        "date": "2026-08-26",
        "embedding": {
            "model": "gemini-embedding-2",
            "dimensions": 768,
            "api_calls": len(cache.api_latencies),
            "median_api_latency_ms": round(
                statistics.median(cache.api_latencies) * 1000,
                3,
            ),
            "retrieval_timings_use_cached_vectors": True,
        },
        "facts": len(CASES),
        "queries": len(CASES) * 2,
        "top_k": 3,
        "repetitions": REPETITIONS,
        "systems": results,
        "architecture_only_not_executed": [
            "Graphiti/Zep temporal graph",
            "Hindsight retain/recall/reflect",
            "Cognee graph plus vector pipeline",
            "Letta core plus archival memory",
            "LangMem LLM extraction/consolidation",
        ],
    }
    print(json.dumps(payload, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
