"""Provider-neutral semantic embedding boundary."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol


class EmbeddingProvider(Protocol):
    """Minimal interface for disposable semantic projection data."""

    model_id: str
    dimensions: int

    def embed_document(self, text: str) -> Sequence[float]:
        """Return a vector optimized for stored evidence."""

    def embed_query(self, text: str) -> Sequence[float]:
        """Return a vector optimized for a retrieval query."""
