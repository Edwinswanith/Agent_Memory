"""Deterministic routing for the frozen memory-query intent taxonomy."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum


class MemoryIntent(StrEnum):
    """Supported deterministic memory-query routes."""

    CURRENT = "current"
    HISTORICAL = "historical"
    EVIDENCE = "evidence"
    SUMMARY = "summary"
    AMBIGUOUS = "ambiguous"


@dataclass(frozen=True, slots=True)
class MemoryQueryRoute:
    """One deterministic route plus the markers that justified it."""

    query: str
    intent: MemoryIntent
    matched_markers: tuple[str, ...]


_ROUTE_MARKERS: tuple[tuple[MemoryIntent, tuple[str, ...]], ...] = (
    (
        MemoryIntent.EVIDENCE,
        ("evidence", "source", "provenance", "why do we believe", "explain"),
    ),
    (
        MemoryIntent.HISTORICAL,
        ("as of", "before", "previously", "what was", "at the time", "historical", "history"),
    ),
    (MemoryIntent.SUMMARY, ("summarize", "summary", "overview", "recap")),
    (MemoryIntent.CURRENT, ("current", "currently", "now", "latest", "active", "present")),
)


def route_memory_query(query: str) -> MemoryQueryRoute:
    """Classify a query without a provider call, using frozen precedence rules."""

    if not isinstance(query, str):
        raise TypeError("query must be a string")
    if not query.strip():
        raise ValueError("query must not be empty")
    normalized = query.casefold()
    matched = tuple(
        marker
        for _, markers in _ROUTE_MARKERS
        for marker in markers
        if _contains_marker(normalized, marker)
    )
    intent = next(
        (
            candidate
            for candidate, markers in _ROUTE_MARKERS
            if any(marker in matched for marker in markers)
        ),
        MemoryIntent.AMBIGUOUS,
    )
    return MemoryQueryRoute(query=query, intent=intent, matched_markers=matched)


def _contains_marker(query: str, marker: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(marker)}(?!\w)", query) is not None
