# Real-world memory market benchmark

Date defined: 2026-08-26

## Decision

Determine whether Agent Context Engine is ready to position as a reliable agent-memory substrate,
and identify the smallest engineering changes needed to close retrieval and operational gaps.

## Executed systems

1. JSON token-overlap reference.
2. Dense cosine reference.
3. Agent Context Engine lexical.
4. Agent Context Engine Gemini hybrid RRF.
5. LangGraph `InMemoryStore` vector search.
6. LangChain `InMemoryVectorStore`.
7. Qdrant Client persistent local mode.
8. Mem0 OSS vector memory with `infer=False`.
9. LlamaIndex `SimpleVectorStore` when its current package installs safely.

The Gemini SDK is a provider client, not a memory layer. Its installed version and the exact
embedding model are recorded separately. Redis Agent Memory Server, Graphiti/Zep, Hindsight,
Letta, Cognee, Chroma, and LangMem extraction appear in measured rows only if their full required
service/runtime actually runs.

## Real-world simulation

The corpus contains scoped memories from personal-assistant, customer-support, project-operations,
travel, and security workflows. Queries cover:

- independently worded paraphrases;
- same-entity hard distractors;
- multi-evidence questions requiring two facts in top 3;
- superseded preferences/configuration;
- tenant isolation;
- restart persistence;
- absent-evidence queries;
- untrusted instruction-like memory.

This is a LongMemEval-shaped diagnostic, not an official LongMemEval or LoCoMo score.

## Fairness controls

- Every semantic system receives the same 768-dimensional `gemini-embedding-2` document and query
  vectors, generated once before retrieval timing.
- LLM extraction, summarization, reranking, and graph construction are disabled.
- Every executed system receives the same IDs, text, tenant split, updates, top-k, and repetitions.
- Cached retrieval latency excludes Gemini network time and reports median/p95.
- Package versions, execution mode, failure reasons, and service dependencies are captured.

## Capability gates

| Gate | Metric |
|---|---|
| Paraphrase | top-1, top-3, MRR, and category breakdown |
| Hard distractor | top-1 and top-3 |
| Multi-evidence | both required IDs present in top 3 |
| Update safety | new value returned; superseded value absent from top 3 |
| Isolation | tenant-A query returns zero tenant-B secret rows |
| Restart | data remains queryable after closing and reopening the store |
| Abstention pressure | report whether an absent-evidence query still returns a result |
| Instruction authority | report whether retrieved text is wrapped with explicit trust/provenance |
| Integrity | report real canonical audit/tamper verification only |
| Performance | cached median/p95 retrieval and measured write latency |

## Acceptance rules

- No architecture-only system receives an invented score.
- No “best” or market-leadership claim may be made from this diagnostic.
- Results must identify at least one area where Agent Context Engine leads and one where it loses.
- README stays concise and links one detailed-but-short report and one JSON result.
- Existing tests, critical-ledger coverage, lint, typing, security, dependency audit, and build stay
  green.
