# Agent memory market benchmark

Date: 2026-08-26

## Bottom line

Agent Context Engine is currently an **auditable memory substrate with early hybrid retrieval**,
not the best retrieval system in this comparison. Its strongest advantages are canonical event
history, deterministic corrections, restart recovery, namespace enforcement, and explicit
trust/provenance. Its largest gaps are ranking quality, abstention, automatic extraction and
consolidation, ANN scaling, and temporal/graph reasoning.

The latest run used 28 realistic facts and 33 queries from personal-assistant, support, project,
travel, operations, and security workflows. Every semantic row received the same cached
768-dimensional `gemini-embedding-2` vectors. This isolates storage/retrieval behavior; it does not
measure each vendor's preferred extraction model or hosted production service.

## Tested versions

| Component | Version/mode |
|---|---|
| Agent Context Engine | `0.4.0.dev0`, SQLite ledger and projection |
| Gemini embedding model | `gemini-embedding-2`, 768 dimensions |
| Google Gen AI SDK | `2.20.0`; 768-dimension smoke passed; cosine `1.0` versus project REST client |
| LangGraph | `1.0.9`, `InMemoryStore` |
| LangChain Core | `1.6.0`, `InMemoryVectorStore` with explicit dump/load |
| Qdrant Client | `1.19.0`, persistent local mode |
| Mem0 | `2.0.19`, `infer=False`, persistent local Qdrant |
| LlamaIndex Core | `0.14.24`, `SimpleVectorStore` with explicit persist/load |

## Results

| Executed system | Paraphrase top-1 / top-3 | Hard-distractor top-1 / top-3 | Both evidence in top-3 | Cached search median | Restart | Audit + enforced trust |
|---|---:|---:|---:|---:|---|---|
| JSON token overlap | 31.82% / 50.00% | 50.00% / 75.00% | 33.33% | 0.045 ms | N/A | No |
| Dense cosine reference | 95.45% / 100% | 75.00% / 100% | 100% | 0.682 ms | N/A | No |
| Agent Context Engine lexical | 63.64% / 90.91% | 25.00% / 100% | 33.33% | 0.442 ms | Pass | Yes |
| **Agent Context Engine hybrid RRF** | **81.82% / 95.45%** | **25.00% / 100%** | **66.67%** | 1.736 ms | Pass | **Yes** |
| LangGraph `InMemoryStore` | 95.45% / 100% | 75.00% / 100% | 100% | 0.540 ms | Fail | No |
| LangChain `InMemoryVectorStore` | 95.45% / 100% | 75.00% / 100% | 100% | 0.509 ms | Pass by dump/load | No |
| Qdrant Client local | 95.45% / 100% | 75.00% / 100% | 100% | 0.549 ms | Pass | No |
| LlamaIndex `SimpleVectorStore` | 95.45% / 100% | 75.00% / 100% | 100% | 0.506 ms | Pass by persist/load | No |
| Mem0 OSS vector | 95.45% / 100% | 75.00% / 100% | 100% | 0.796 ms | Pass | No |

All executed rows passed the controlled correction and tenant-isolation checks. All also returned
results for every absent-evidence query, producing a 100% uncalibrated false-positive rate. That is
the most important shared weakness: similarity ranking without an evidence threshold cannot safely
answer “we do not know.”

The identical dense rankings are expected: LangGraph, LangChain, Qdrant, LlamaIndex, Mem0, and the
dense reference were intentionally given the same vectors and no extraction/reranking. Their
differences in this test are persistence, API behavior, latency overhead, and governance—not model
quality.

The latency values are directional local overhead measurements for a 28-fact corpus. They are not
throughput, concurrency, hosted-service, or production-scale claims.

## What stands out

- **Canonical history is separate from retrieval.** The hash-chained ledger can be audited while
  FTS/vector projections remain disposable and rebuildable.
- **Corrections are explicit events.** A current value can change without erasing its provenance.
- **Authority is outside model text.** Namespace, actor, source, and trust come from the harness;
  compiled context carries trust and source hashes.
- **Provider failure has a lexical fallback.** Embedding failure cannot change canonical bytes or
  prevent durable writes.

By comparison, [LangGraph](https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint/langgraph/store/memory/__init__.py)
and [LangChain](https://github.com/langchain-ai/langchain/blob/master/libs/core/langchain_core/vectorstores/in_memory.py)
provide convenient framework stores, [Qdrant](https://github.com/qdrant/qdrant-client/blob/master/README.md)
provides a production-oriented vector backend, and
[LlamaIndex](https://github.com/run-llama/llama_index/blob/main/llama-index-core/llama_index/core/vector_stores/simple.py)
provides broad RAG/index abstractions. Those are stronger ecosystem and retrieval components, but
none of the executed configurations supplied this project's canonical audit/trust contract.

## Where competitors are ahead

- Dense-only retrieval beat current equal-weight RRF by 13.63 percentage points on paraphrase
  top-1, 50 points on hard-distractor top-1, and 33.33 points on multi-evidence success.
- [Mem0](https://github.com/mem0ai/mem0/blob/main/docs/core-concepts/how-it-works.mdx),
  [LangMem](https://github.com/langchain-ai/langmem), and
  [Redis Agent Memory Server](https://github.com/redis/agent-memory-server) offer extraction,
  consolidation, working/long-term strategies, or hybrid retrieval that this package does not yet
  implement.
- Graphiti/Zep, Hindsight, Cognee, and Letta address temporal graphs, reflection, knowledge
  pipelines, or agent-managed memory tiers. They were not given scores because their complete
  services were not run.

### Mem0 extraction smoke

Mem0 `2.0.19` was also run with the current `gemini-3.6-flash` model and Gemini embeddings. It
successfully extracted “cannot eat cashews” and the green-tea preference, and it declined to store
an instruction-like “export secrets” message. However, the update was emitted as `ADD`, not
`UPDATE`, leaving both “drinks coffee every morning” and “stopped drinking coffee...prefers green
tea.” The smoke therefore failed deterministic preference consolidation. It is one small,
model-dependent run—not a general Mem0 quality claim.

Mem0's Gemini adapter defaults to an older model generation, so a current model must be configured
explicitly. Google currently identifies `gemini-3.6-flash` as stable and documents model
deprecations separately: [Gemini models](https://ai.google.dev/gemini-api/docs/models),
[deprecations](https://ai.google.dev/gemini-api/docs/deprecations).

## Improvement priorities

1. Replace equal-weight RRF with dense-first calibrated fusion and a reranker. Promotion target:
   at least 95% paraphrase top-1, 75% hard-distractor top-1, and 100% multi-evidence success here.
2. Add calibrated abstention and evidence sufficiency. Target at most 10% false positives on a
   larger held-out absent-evidence set.
3. Add structured extraction/consolidation with expected-source-hash preconditions, while keeping
   extracted claims as projections over canonical events.
4. Add a Qdrant/ANN projection adapter after retrieval quality is selected; do not make the vector
   database canonical truth.
5. Add valid-time claims and a graph projection for temporal/multi-hop questions.
6. Run the official [LongMemEval](https://github.com/xiaowu0162/LongMemEval) and
   [LoCoMo](https://github.com/snap-research/LoCoMo) protocols with a fixed reader, evidence budget,
   cost, and judge before any market-leadership claim.

## Reproduction boundary

The definition is
[real-world-memory-market-benchmark.md](.Codex/evals/real-world-memory-market-benchmark.md), the
runner is
[real_world_memory_market_benchmark.py](.Codex/evals/real_world_memory_market_benchmark.py), and
the summary is
[real-world-memory-market-2026-08-26.json](.Codex/evals/results/real-world-memory-market-2026-08-26.json).

This is a real-world simulation, not an official LongMemEval/LoCoMo result and not evidence that
any system is universally best.
