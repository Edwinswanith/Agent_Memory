"""Compare exact-token JSON retrieval with lexical and Gemini-hybrid memory."""

from __future__ import annotations

import json
import os
import re
import statistics
import tempfile
import time
from pathlib import Path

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
    ("vehicle", "Ada owns a blue Tesla Model 3.", "blue Tesla", "What vehicle does she drive?"),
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
TOKEN = re.compile(r"[a-z0-9]+")


def tokens(text: str) -> set[str]:
    return set(TOKEN.findall(text.casefold()))


def json_search(facts: dict[str, str], query: str, top_k: int = 3) -> list[str]:
    query_tokens = tokens(query)
    ranked = sorted(
        ((len(query_tokens & tokens(text)), memory_id) for memory_id, text in facts.items()),
        reverse=True,
    )
    return [memory_id for overlap, memory_id in ranked[:top_k] if overlap]


def score(rows: list[list[str]]) -> dict[str, float]:
    expected = [case[0] for case in CASES]
    return {
        "top1_recall": round(
            sum(
                bool(found) and found[0] == target
                for found, target in zip(rows, expected, strict=True)
            )
            / len(CASES),
            4,
        ),
        "top3_recall": round(
            sum(target in found[:3] for found, target in zip(rows, expected, strict=True))
            / len(CASES),
            4,
        ),
    }


def context() -> AppendContext:
    return AppendContext(
        scope=IdentityScope("benchmark:user:ada"),
        actor_id="paraphrase-benchmark",
        source_type=SourceType.TOOL,
        trust=MemoryTrust.UNTRUSTED,
    )


def run_engine(*, embedder: GeminiEmbeddingProvider | None) -> dict[str, object]:
    exact_rows: list[list[str]] = []
    paraphrase_rows: list[list[str]] = []
    latencies: list[float] = []
    with tempfile.TemporaryDirectory(prefix="paraphrase-memory-") as directory:
        root = Path(directory)
        with SQLiteMemoryEngine(
            root / "ledger.sqlite3",
            root / "projection.sqlite3",
            append_context=context(),
            embedder=embedder,
        ) as memory:
            for index, (memory_id, fact, _, _) in enumerate(CASES):
                memory.remember(fact, memory_id=memory_id, operation_id=f"fact-{index}")
            for _, _, exact, paraphrase in CASES:
                started = time.perf_counter()
                exact_rows.append([row.memory.memory_id for row in memory.search(exact, top_k=3)])
                latencies.append(time.perf_counter() - started)
                started = time.perf_counter()
                paraphrase_rows.append(
                    [row.memory.memory_id for row in memory.search(paraphrase, top_k=3)]
                )
                latencies.append(time.perf_counter() - started)
    return {
        "exact": score(exact_rows),
        "paraphrase": score(paraphrase_rows),
        "median_query_latency_ms": round(statistics.median(latencies) * 1000, 3),
    }


def main() -> None:
    facts = {memory_id: fact for memory_id, fact, _, _ in CASES}
    exact_json = [json_search(facts, exact) for _, _, exact, _ in CASES]
    paraphrase_json = [json_search(facts, paraphrase) for _, _, _, paraphrase in CASES]
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        raise SystemExit("GEMINI_API_KEY is required")
    result = {
        "dataset": "12 private facts with paired exact and paraphrase queries",
        "json_token_overlap": {
            "exact": score(exact_json),
            "paraphrase": score(paraphrase_json),
        },
        "agent_memory_lexical": run_engine(embedder=None),
        "agent_memory_gemini_hybrid": run_engine(
            embedder=GeminiEmbeddingProvider(key, dimensions=768)
        ),
        "model": "gemini-embedding-2",
        "dimensions": 768,
    }
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
