from __future__ import annotations

import pytest

from agent_context_engine import MemoryIntent, route_memory_query


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("What is the current Atlas production region?", MemoryIntent.CURRENT),
        ("Which owner is active now?", MemoryIntent.CURRENT),
        ("What was the Atlas region before August 20?", MemoryIntent.HISTORICAL),
        ("As of 2026-08-01, who owned Atlas?", MemoryIntent.HISTORICAL),
        ("Why do we believe Atlas is in us-east-1?", MemoryIntent.EVIDENCE),
        ("Show the source and provenance for this value", MemoryIntent.EVIDENCE),
        ("Summarize everything known about Atlas", MemoryIntent.SUMMARY),
        ("Give me a memory overview", MemoryIntent.SUMMARY),
        ("Tell me about Atlas", MemoryIntent.AMBIGUOUS),
    ],
)
def test_router_classifies_frozen_intent_taxonomy(query: str, expected: MemoryIntent) -> None:
    route = route_memory_query(query)

    assert route.intent is expected
    assert route.query == query


def test_router_is_deterministic_and_reports_matched_markers() -> None:
    query = "Show the evidence for what was active before August"

    first = route_memory_query(query)
    second = route_memory_query(query)

    assert first == second
    assert first.intent is MemoryIntent.EVIDENCE
    assert "evidence" in first.matched_markers
    assert "before" in first.matched_markers


@pytest.mark.parametrize("query", ["", "   ", 42, None])
def test_router_rejects_empty_or_untyped_queries(query: object) -> None:
    with pytest.raises((TypeError, ValueError), match="query"):
        route_memory_query(query)  # type: ignore[arg-type]
