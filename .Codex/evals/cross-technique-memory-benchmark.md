# Cross-technique memory benchmark

Date defined: 2026-08-26

## Purpose

Compare retrieval techniques and runnable open-source memory stores without changing the fact
corpus, query wording, embedding model, top-k budget, or tenant boundary.

## Systems

1. Minimal JSON token-overlap baseline.
2. Dense cosine reference implementation.
3. Agent Context Engine lexical-only.
4. Agent Context Engine Gemini dense + lexical RRF.
5. LangGraph `InMemoryStore` with vector indexing, executed from a pinned package.
6. Mem0 OSS with `infer=False`, local Qdrant, and the shared cached embedder, executed from a
   pinned package when installation fits the machine safely.

Graphiti/Zep, Hindsight, Cognee, Letta, and LangMem extraction are architecture comparisons only
unless their required database/service and extraction model are actually executed. They must not
appear in measured-result rows otherwise.

## Fairness controls

- Corpus: the same 12 private facts used by the remediation paraphrase benchmark.
- Queries: one exact and one independently written paraphrase per fact.
- Retrieval budget: top 3.
- Embeddings: `gemini-embedding-2`, 768 dimensions, asymmetric document/query formatting.
- Gemini document/query vectors are computed once and cached before system timing.
- Retrieval latency excludes network embedding generation for every system.
- LLM fact extraction is disabled for systems that permit it; this benchmark measures storage and
  retrieval, not extraction quality.
- Every system receives the same memory IDs and user/namespace partition when its API permits it.
- Package names and exact installed versions are captured in the result.

## Capability gates

| ID | Gate | Pass condition |
|---|---|---|
| CTM-01 | Exact recall | Report top-1 and top-3; do not use exact recall as the primary quality claim. |
| CTM-02 | Paraphrase recall | Report top-1, top-3, MRR, and per-case ranks. |
| CTM-03 | Correction | Search after an update returns the new value and not the superseded value in top 3. |
| CTM-04 | Isolation | A query in tenant A never returns the unique tenant-B secret. |
| CTM-05 | Latency | Report median and p95 retrieval latency with cached vectors. |
| CTM-06 | Integrity | Report whether the system supplies canonical audit/tamper verification; do not simulate it. |
| CTM-07 | Reproducibility | Store script, package versions, raw JSON, machine note, and failure reasons. |

## Regression gates

- Existing 278-test suite remains green.
- Ruff, formatting, strict mypy, Bandit, build, and diff checks pass.
- README labels measured libraries, technique references, and architecture-only comparisons
  separately.

## Promotion rule

No “best,” “state of the art,” or named-system superiority claim is allowed from this 12-fact
microbenchmark. It is a diagnostic gate for selecting the next LongMemEval/LoCoMo experiment.
