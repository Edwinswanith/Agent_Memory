# Research and Repository Map

Date reviewed: 2026-08-22

This file records the ideas used in the redesign. Reported performance numbers in papers and repository READMEs are claims about their authors' test setups. They are not evidence that the same gains will transfer to this package or to another agent workload.

## MAGE: Memory as a Hierarchical Execution State

Identifier: arXiv 2606.06090

Useful idea:

- Represent long-horizon execution as a hierarchical state tree.
- Keep an active branch rather than replaying a flat transcript.
- Support Grow, Compress, Maintain, and Revise operations.

Applied here:

- Branchable task tree
- Active root-to-current path
- Rollback and abandoned-branch exclusion
- Checkpoints that require later validation

Not copied:

- The package does not claim the same benchmark gains.
- Compression cannot replace raw history until validated.

## MemCon: Memory as a Controlled Process

Identifier: arXiv 2607.13591
Repository: `ericjiang18/MemCon`

Useful idea:

- Treat memory operations as context-dependent decisions.
- Use a lightweight online policy to select retrieval depth and operation.
- Include a no-memory action because retrieval can be harmful or wasteful.

Applied here:

- Query-mode routing
- Multiple retrieval profiles
- Optional contextual UCB controller
- Outcome and cost feedback

Hardening added here:

- Feedback must be authoritative, event-backed, scoped, and idempotent.
- Exploration is off by default.

## ClawVM: Virtual Memory for Agent Harnesses

Identifier: arXiv 2604.10352

Useful idea:

- Keep memory management at the harness boundary.
- Use typed pages and minimum-fidelity guarantees.
- Validate writeback rather than allowing arbitrary memory mutation.

Applied here:

- Typed context pages
- Pinned constraints and plans
- Explicit `ContextBudgetError`
- No pointer-only context without a resolver tool

## TrustMem

Identifier: arXiv 2606.25161

Useful idea:

- Verify memory transitions for coverage, preservation, and faithfulness.

Applied here:

- Local transition verifier
- Source and authority checks
- Quarantine instead of silent overwrite

Limitation:

- The deterministic verifier checks declared invariants. It cannot prove that an extracted summary captured every semantically important detail.

## MemStrata

Identifier: arXiv 2606.26511

Useful idea:

- Contradictory facts can be more embedding-similar than duplicates.
- Evolving state requires explicit temporal stratification rather than vector-only retrieval.

Applied here:

- Canonical-value state transitions
- Bi-temporal valid and transaction time
- Exact historical lookup
- Quarantined competing claims
- Temporal tombstones

## Verifiable Memory

Identifier: arXiv 2608.03137
Repository: `Sun-SYSU-24/VerMem`

Useful idea:

- Keep long-term memory, active context, and episodic history logically separate.
- Combine local transition checks with global trajectory verification.

Applied here:

- Separate state, execution, evidence, and skill projections
- Local verifier
- Namespace-wide global audit

Not copied:

- This starter does not include the authors' SFT and reinforcement-learning curriculum.

## LycheeMemory V2

Identifier: arXiv 2608.12990

Useful idea:

- Consolidate at semantic or task segments rather than running expensive extraction after every message.

Applied here:

- `SegmentedProjectionWorker`
- Idle, topic, checkpoint, terminal, and size boundaries
- One inferred projection event per generated batch
- Exact source-event provenance

## MemoryArena

Repository: `SalesforceAIResearch/MemoryArena`

Useful idea:

- Conversational recall benchmarks do not prove agentic performance.
- Evaluation must test task execution, state tracking, and long-horizon behavior.

Applied here:

- Benchmark plan focuses on end-task success, failed-branch contamination, state exactness, and premise awareness.

## LongMemEval-V2

Useful idea:

- Evaluate static state, dynamic state, workflow knowledge, environment-specific lessons, and premise awareness over large histories.

Applied here:

- Historical and transaction-time tests
- Correct abstention
- Procedure and execution-state evaluation categories

## Mem0

Repository: `mem0ai/mem0`

Useful idea:

- Hybrid semantic, lexical, entity, and temporal retrieval
- Atomic extraction and user, session, and agent scopes

Applied here:

- Multi-channel evidence retrieval
- RRF fusion
- Entity and temporal signals

Architectural difference:

- This package does not use retrieval to select current authoritative state.

## Hindsight

Useful idea:

- Separate retaining, recalling, and reflecting.
- Combine semantic, lexical, temporal, and relational candidate channels.
- Fuse heterogeneous ranks before bounded cross-encoder reranking.
- Separate retrieval depth from returned token budget.

Applied here:

- Weighted Reciprocal Rank Fusion
- Bounded reranking after inexpensive candidate generation
- Retrieval profiles and token-bounded typed pages

Architectural difference:

- Current state and active execution are exact projections, not products of evidence retrieval.
- Namespace, permission, branch, and taint filters are hard pre-ranking constraints.

## Graphiti

Repository: `getzep/graphiti`

Useful idea:

- Temporal entity relationships, validity windows, and provenance can improve dynamic relational queries.

Decision here:

- A graph is optional and derived.
- It is not in the default build because it does not solve active execution state or exact current-state selection.

## LangMem

Repository: `langchain-ai/langmem`

Useful idea:

- Separate hot-path memory tools from background extraction and consolidation.

Applied here:

- Critical events and state updates can be synchronous.
- Segment extraction and index rebuilding are designed for background execution.

## Letta

Useful idea:

- Persistent agent identity and long-horizon state.
- Agent-editable memory, prompts, and skills.
- Version-controlled context and background consolidation.

Architectural difference:

- Agent-authored content cannot become canonical truth or an active high-risk skill without independent verification.
- State, execution, evidence, and skills remain separate projections with different truth and lifecycle rules.

## MemOS

Repository: `MemTensor/MemOS`

Useful idea:

- Exact deduplication, hybrid retrieval, RRF, MMR, task summaries, and skill evolution.

Applied here:

- Evidence-level deduplication and provenance
- Hybrid retrieval and diversity
- Verified skill lifecycle

Architectural difference:

- Skill promotion requires independently identified outcome runs rather than an unaudited count.

## Evaluation rule

No paper or repository should be selected because its benchmark headline is highest. The useful comparison is component-level:

```text
Which state representation prevents this failure?
Which verifier blocks this corruption path?
Which retrieval channel answers this query type?
Which benchmark reflects the actual agent task?
What is the added latency, token cost, and operational burden?
What is the cost per independently verified successful task?
```

The final architecture deliberately combines compatible ideas while rejecting unnecessary complexity.

## Neutral comparison rule

The updated audit does not establish that this architecture is universally better than Mem0, Hindsight, Zep or Graphiti, Letta, LangMem, MemOS, or framework-native memory systems. Structural advantages are hypotheses until a neutral benchmark controls:

```text
base model and temperature
tools and retry policy
task set and data access
token ceiling and latency limit
outcome verifier
security suite
```

Report end-task success, exact state and historical accuracy, correct abstention, failed-branch contamination, unsafe skill execution, poisoning success, namespace leakage, cached and uncached tokens, latency, dollar cost, cost per successful task, and provenance coverage.

Use paired statistical analysis rather than vendor headline numbers. The full protocol is maintained in [MARKET_COMPARISON_PROTOCOL.md](MARKET_COMPARISON_PROTOCOL.md).

## Hardened-audit design decisions

The following additions come from the updated architecture audit rather than from adopting one external memory product:

- Exact multiple-choice-knapsack optimization for typed-page fidelity under hard residency and token constraints.
- Provider profiles for tokenizer, limits, prices, cache semantics, usage parsing, embeddings, and reranking.
- Framework adapters separated from provider profiles to avoid pairwise integration growth.
- Assertion-versus-mention handling for exact identifiers.
- Corpus-level failed-branch exclusion before ranking.
- Bayesian reliability as a stronger production gate for skill activation.

These mechanisms still require local source verification and live workload evaluation.
