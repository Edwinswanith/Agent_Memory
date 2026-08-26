from __future__ import annotations

import pytest

from agent_context_engine import QueryProfile, retrieval_weights


@pytest.mark.parametrize(
    ("query", "profile", "lexical", "semantic"),
    [
        ("What happened to zxq731?", QueryProfile.EXACT, 0.8, 0.2),
        ('Find "release-candidate"', QueryProfile.EXACT, 0.8, 0.2),
        ("Run with --region", QueryProfile.EXACT, 0.8, 0.2),
        ("Are there any food restrictions?", QueryProfile.CONCEPTUAL, 0.3, 0.7),
        ("How is this related to deployment?", QueryProfile.CONCEPTUAL, 0.3, 0.7),
        ("Atlas deployment owner", QueryProfile.BALANCED, 0.5, 0.5),
    ],
)
def test_retrieval_weights_follow_frozen_query_profiles(
    query: str,
    profile: QueryProfile,
    lexical: float,
    semantic: float,
) -> None:
    weights = retrieval_weights(query)

    assert weights.profile is profile
    assert weights.lexical == lexical
    assert weights.semantic == semantic
    assert weights.lexical + weights.semantic == 1.0


def test_retrieval_weights_are_deterministic() -> None:
    query = "Why did zxq731 fail?"

    first = retrieval_weights(query)
    second = retrieval_weights(query)

    assert first == second
    assert first.profile is QueryProfile.EXACT


@pytest.mark.parametrize("query", ["", " ", 42, None])
def test_retrieval_weights_reject_invalid_queries(query: object) -> None:
    with pytest.raises((TypeError, ValueError), match="query"):
        retrieval_weights(query)  # type: ignore[arg-type]
