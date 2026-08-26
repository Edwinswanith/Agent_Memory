"""Ledger-backed current-memory projection and retrieval."""

from agent_context_engine.memory.embedding import EmbeddingProvider
from agent_context_engine.memory.engine import SQLiteMemoryEngine
from agent_context_engine.memory.gemini import GeminiEmbeddingProvider
from agent_context_engine.memory.model import (
    AppendContext,
    CompiledContext,
    IdentityScope,
    MemoryRecord,
    MemorySearchResult,
    MemoryTrust,
)
from agent_context_engine.memory.sqlite_projection import QuarantinedProjectionEvent

__all__ = (
    "AppendContext",
    "CompiledContext",
    "EmbeddingProvider",
    "GeminiEmbeddingProvider",
    "IdentityScope",
    "MemoryRecord",
    "MemorySearchResult",
    "MemoryTrust",
    "QuarantinedProjectionEvent",
    "SQLiteMemoryEngine",
)
