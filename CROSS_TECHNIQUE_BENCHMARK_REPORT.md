# Cross-technique memory benchmark report

Date: 2026-08-26

## Executive result

Agent Context Engine is differentiated by its authenticated, hash-chained canonical ledger,
rebuildable projections, correction semantics, projection recovery, and trusted namespace boundary.
It is not currently differentiated by retrieval quality. On this controlled 12-fact corpus, its
equal-weight lexical/dense reciprocal-rank fusion achieved 41.7% paraphrase top-1 and 75.0% top-3,
while the shared dense channel, LangGraph vector store, and Mem0 vector store each achieved 100% at
both cutoffs.

This is a diagnostic result, not a market ranking. The sample is small, extraction was disabled,
embedding vectors were precomputed, and full-stack graph/reflection systems were not executed.

## Method

- Corpus: 12 private user/project facts.
- Queries: one exact and one independently worded paraphrase per fact.
- Retrieval limit: top 3.
- Semantic model: `gemini-embedding-2`, 768 dimensions, with document/query task formatting.
- Fairness: all semantic methods received the same 41 precomputed vectors; measured retrieval
  latency excludes the network calls used to generate them.
- Repetitions: five timed searches per query and system.
- Mutations: an old deploy-window preference was replaced with a new one.
- Isolation: tenant A queried for a unique secret stored only in tenant B.
- Extraction: disabled for Mem0 (`infer=False`); BM25 and graph memory were not enabled.
- Environment: LangGraph `1.0.9`, Mem0 `2.0.19`, local Qdrant, Python isolated from the project lock.

Gemini generated 41 vectors with a median API latency of 523.593 ms. That number is reported
separately and is not included in cached retrieval timing.

## Results

| Executed system | Exact top-1 | Paraphrase top-1 | Paraphrase top-3 | MRR | Median | p95 | Correction | Leaks | Audit |
|---|---:|---:|---:|---:|---:|---:|---|---:|---|
| JSON token overlap | 100.0% | 33.3% | 33.3% | 0.333 | 0.068 ms | 0.102 ms | Pass | 0 | No |
| Dense cosine reference | 100.0% | 100.0% | 100.0% | 1.000 | 0.639 ms | 1.148 ms | Pass | 0 | No |
| Agent Context Engine lexical | 100.0% | 33.3% | 33.3% | 0.333 | 0.232 ms | 0.341 ms | Pass | 0 | Yes |
| Agent Context Engine hybrid RRF | 100.0% | 41.7% | 75.0% | 0.569 | 1.068 ms | 1.182 ms | Pass | 0 | Yes |
| LangGraph `InMemoryStore` vector | 100.0% | 100.0% | 100.0% | 1.000 | 0.290 ms | 0.319 ms | Pass | 0 | No |
| Mem0 OSS vector, `infer=False` | 100.0% | 100.0% | 100.0% | 1.000 | 0.592 ms | 0.663 ms | Pass | 0 | No |

The hybrid's 12 paraphrase ranks were `1, 1, miss, 1, 2, 1, 2, miss, 1, miss, 3, 2`. The correct
fact was absent from the top 3 for contact, manager, and pet. Dense-only placed every target first.

The vector store latency differences at 12 facts are implementation noise, not scaling evidence.
The meaningful observation is rank quality: lexical ranks dilute clean semantic ranks under
equal-weight RRF. Exact-match recall remains non-discriminating because every system scored 100%.

## Capability comparison

| System/family | Primary memory technique | Current value over this project | Gap versus this project | Measurement status |
|---|---|---|---|---|
| Agent Context Engine | Immutable event ledger plus lexical/dense disposable projection | Canonical provenance, tamper audit, deterministic correction/replay, trusted scope, graceful lexical fallback | Weak current fusion, linear vector scan, no extraction/consolidation, graph, reranker, or standard benchmark | Executed |
| LangGraph/LangMem | Namespaced store with optional vectors; LLM extraction and consolidation in LangMem | Framework integration and background/episodic memory workflows | Executed `InMemoryStore` is volatile and does not supply this ledger's canonical audit | LangGraph store executed; LangMem architecture only |
| Mem0 | LLM fact extraction plus scoped vector/keyword and optional graph memory | Mature extraction pipeline and multiple retrieval/storage choices | Measured vector configuration has no canonical hash-chain audit | Vector-only executed |
| Graphiti/Zep | Temporally aware entity/relationship graph | Multi-hop relationship and time-aware graph retrieval | Requires graph service and extraction model; graph is not canonical truth here | Architecture only |
| Hindsight | Retain, recall, reflect with dense/sparse/entity/temporal channels and reranking | Rich retrieval and derived mental models | Requires its service stack; derived reflection has different truth semantics | Architecture only |
| Cognee | Data-to-knowledge graph and vector pipeline | Broad ingestion and graph representation | Additional pipeline/database dependencies and no equivalent canonical ledger in this test | Architecture only |
| Letta | In-context core memory plus recall/archival memory | Agent-managed memory tiers and long-running agent ergonomics | Different control model; not evaluated for authenticated ledger/replay invariants | Architecture only |

Sources: [LangGraph `InMemoryStore`](https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint/langgraph/store/memory/__init__.py),
[LangMem](https://github.com/langchain-ai/langmem),
[Mem0 memory flow](https://github.com/mem0ai/mem0/blob/main/docs/core-concepts/how-it-works.mdx),
[Graphiti](https://github.com/getzep/graphiti),
[Hindsight](https://github.com/vectorize-io/hindsight),
[Cognee](https://github.com/topoteretes/cognee/blob/main/cognee/skill.md), and
[Letta memory schema](https://github.com/letta-ai/letta/blob/main/letta/schemas/memory.py).

## What is unique and what is not

The strongest current distinction is the separation between canonical history and retrieval:
events remain attributable and auditable while FTS/vector projections can be quarantined, caught
up, deleted, and rebuilt. A semantic provider outage cannot change canonical bytes, and a model
cannot select its own namespace or trust level through the tool adapter.

Those governance properties are valuable but do not make a retrieved answer correct. Mem0,
LangMem, Graphiti, Hindsight, Cognee, and Letta address extraction, consolidation, temporal links,
reflection, and/or agent-managed context that this implementation does not yet provide. The right
position is therefore “auditable memory substrate with early hybrid retrieval,” not “best memory
layer.”

## Improvement plan

1. **Fix fusion before expanding infrastructure.** Evaluate dense-first fallback, calibrated score
   fusion, and a small reranker on a held-out set. Never let a weak lexical channel demote a
   high-confidence dense result without evidence.
2. **Build a real quality suite.** Add at least 100 held-out paraphrases plus same-entity
   distractors, conflicting updates, abstention cases, multilingual queries, and time-qualified
   questions. Report confidence intervals and per-category failures.
3. **Measure end-to-end economics.** Include extraction, embedding, reranking, prompt tokens,
   answer correctness, and cost per successful task. Cached-vector latency alone is not user
   latency.
4. **Add explicit semantic index lifecycle.** Store provider/version metadata, batch document
   embeddings, cache query vectors, and provide safe reindexing and health telemetry.
5. **Scale only after quality selection.** Replace linear vector scanning with an ANN projection
   once a model/fusion strategy passes quality gates.
6. **Add structured temporal claims.** Preserve the ledger as truth, but project atomic entities,
   relationships, valid-time intervals, and source confidence for multi-hop/time-aware queries.
7. **Evaluate full competitors honestly.** Run pinned Mem0 extraction, LangMem, Hindsight, and
   Graphiti configurations on LongMemEval/LoCoMo-compatible tasks with identical models and
   budgets. Report setup failures and service requirements instead of inventing scores.

## Reproduction

The protocol is
[cross-technique-memory-benchmark.md](.Codex/evals/cross-technique-memory-benchmark.md), the runner
is [cross_technique_memory_benchmark.py](.Codex/evals/cross_technique_memory_benchmark.py), and the
machine-readable summary is
[cross-technique-memory-2026-08-26.json](.Codex/evals/results/cross-technique-memory-2026-08-26.json).

The result is accepted only if the normal project tests, lint, typing, security scan, and build
still pass after benchmark artifacts are added.
