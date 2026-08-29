"""Deterministic query profiles for hybrid retrieval weighting."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum


class QueryProfile(StrEnum):
    """Frozen retrieval profiles selected from observable query shape."""

    EXACT = "exact"
    CONCEPTUAL = "conceptual"
    BALANCED = "balanced"


@dataclass(frozen=True, slots=True)
class RetrievalWeights:
    """Lexical and semantic contributions for weighted RRF."""

    profile: QueryProfile
    lexical: float
    semantic: float


_QUOTED_PATTERN = re.compile(r"[\"“][^\"”]+[\"”]")
_IDENTIFIER_PATTERN = re.compile(r"(?<!\w)(?:--[a-z][\w-]*|[\w-]*\d[\w-]*)(?!\w)", re.I)
_CONCEPTUAL_MARKERS = (
    "how",
    "why",
    "related",
    "similar",
    "restriction",
    "restrictions",
    "preference",
    "preferences",
    "should i",
    "what do you know",
)


def retrieval_weights(query: str) -> RetrievalWeights:
    """Choose frozen hybrid weights without a provider call."""

    if not isinstance(query, str):
        raise TypeError("query must be a string")
    if not query.strip():
        raise ValueError("query must not be empty")
    normalized = query.casefold()
    if _QUOTED_PATTERN.search(query) or _IDENTIFIER_PATTERN.search(query):
        return RetrievalWeights(QueryProfile.EXACT, lexical=0.8, semantic=0.2)
    if any(_contains_marker(normalized, marker) for marker in _CONCEPTUAL_MARKERS):
        return RetrievalWeights(QueryProfile.CONCEPTUAL, lexical=0.3, semantic=0.7)
    return RetrievalWeights(QueryProfile.BALANCED, lexical=0.5, semantic=0.5)


def _contains_marker(query: str, marker: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(marker)}(?!\w)", query) is not None
