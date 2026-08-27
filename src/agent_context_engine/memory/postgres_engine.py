"""Deployment-shared PostgreSQL memory engine."""

from __future__ import annotations

from pathlib import Path

from agent_context_engine.memory.embedding import EmbeddingProvider
from agent_context_engine.memory.engine import _LedgerMemoryEngine
from agent_context_engine.memory.model import AppendContext
from agent_context_engine.store import PostgresEventLedger


class PostgresMemoryEngine(_LedgerMemoryEngine):
    """Shared durable ledger with a rebuildable local SQLite retrieval projection.

    Each process uses its own projection path and synchronizes it from PostgreSQL before reads and
    writes. PostgreSQL remains the only canonical state; projection loss does not lose memory.
    """

    def __init__(
        self,
        dsn: str,
        projection_path: str | Path,
        *,
        append_context: AppendContext,
        epoch_id: str = "epoch-1",
        embedder: EmbeddingProvider | None = None,
        initialize_schema: bool = True,
    ) -> None:
        if not isinstance(append_context, AppendContext):
            raise TypeError("append_context must be an AppendContext")
        ledger = PostgresEventLedger(
            dsn,
            epoch_id=epoch_id,
            initialize_schema=initialize_schema,
        )
        super().__init__(
            ledger,
            projection_path,
            append_context=append_context,
            embedder=embedder,
        )
