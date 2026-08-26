from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from agent_context_engine import (
    AppendContext,
    IdentityScope,
    MemoryTrust,
    SourceType,
    SQLiteMemoryEngine,
)

BASE_TIME = datetime(2026, 8, 25, 9, 0, tzinfo=UTC)


class _AdversarialExactEmbedder:
    model_id = "adversarial-exact-v1"
    dimensions = 2

    def embed_document(self, text: str) -> tuple[float, ...]:
        return (1.0, 0.0) if "semantic distractor" in text else (0.0, 1.0)

    def embed_query(self, text: str) -> tuple[float, ...]:
        del text
        return (1.0, 0.0)


def engine(tmp_path: Path) -> SQLiteMemoryEngine:
    return SQLiteMemoryEngine(
        tmp_path / "retrieval-ledger.sqlite3",
        tmp_path / "retrieval-projection.sqlite3",
        append_context=AppendContext(
            scope=IdentityScope("org:acme/user:ada"),
            actor_id="trusted-retrieval-test",
            source_type=SourceType.USER,
            trust=MemoryTrust.TRUSTED,
        ),
        embedder=_AdversarialExactEmbedder(),
    )


def test_exact_identifier_weight_overrides_newer_semantic_distractor(tmp_path: Path) -> None:
    with engine(tmp_path) as memory:
        memory.remember(
            "Incident zxq731 requires the hardware-key recovery path.",
            memory_id="exact-incident",
            operation_id="exact-incident-write",
            event_time=BASE_TIME,
        )
        memory.remember(
            "A semantic distractor about an unrelated account.",
            memory_id="semantic-distractor",
            operation_id="semantic-distractor-write",
            event_time=BASE_TIME + timedelta(seconds=1),
        )

        result = memory.search("What happened to zxq731?", top_k=2)

    assert [item.memory.memory_id for item in result] == [
        "exact-incident",
        "semantic-distractor",
    ]
    assert result[0].channel == "hybrid"
    assert result[0].profile == "exact"
    assert result[0].score > result[1].score
