# Architecture Review: From Memory Fabric to an Agent Context Operating Layer

## Verdict

The first design was directionally useful but not strong enough for long-horizon agents.

It improved on naive transcript dumping by adding typed records, temporal fields, provenance, hybrid retrieval, RRF, reranking hooks, MMR, and token budgets. Those are worthwhile retrieval techniques. The failure was more fundamental: it still modeled almost everything as a retrievable memory record.

That creates one dangerous assumption:

> If the right text can be retrieved, the agent can reconstruct the right state.

That assumption breaks when actions depend on prior actions, state changes over time, failures create invalid branches, and the cost of recalling the wrong fact is larger than the cost of recalling nothing.

The better architecture treats memory as one part of a broader context-management system.

The 2026-08-22 hardened audit goes further: context selection is now explicitly risk-aware, provider-cache-aware, and cost-aware; framework lifecycle adapters are separated from model-provider profiles; and typed context pages are selected with an exact optimizer rather than a greedy heuristic.

The updated audit reports 48 passing package tests and a separate 150-scenario deterministic catalogue after correcting two retrieval failures. Those are audit-reported results from an external release and cannot be reproduced until its source and fixtures are imported. This checkout now contains a separately versioned clean-room canonical-codec and SQLite-ledger slice; it does not implement the broader audited engine.

## Concrete defects in v1

### 1. A changed state value could be merged as a duplicate

The v1 write path looked up an active record by `fact_key`, embedded the new text, and used a near-duplicate threshold to decide whether to reinforce or supersede.

That is wrong. These two statements are semantically similar but operationally contradictory:

```text
Firmware version is 1.20.5
Firmware version is 1.20.6
```

A state transition must compare canonical values and authority, not sentence similarity.

### 2. Historical queries were structurally fragile

The v1 retrieval path focused on active memories. Superseded records were marked inactive, which made the promised historical behavior difficult or impossible through the same retrieval functions.

A historical record is not stale garbage. It is the correct answer for a past valid-time query.

### 3. Proof counts collapsed provenance

Reinforcing one memory by incrementing `proof_count` loses the identity, trust, time, and content of each supporting source.

Five independent tool results are not equivalent to one assistant claim repeated five times.

V2 stores source events independently and links all evidence to the state version.

### 4. Flat episodic memory contaminates active execution

A semantic memory store does not know which past action belongs to the currently valid execution branch.

When an agent tries approach A, fails, rolls back, and succeeds with approach B, both traces may remain semantically relevant. Retrieval can mix them and reintroduce the failed action.

V2 stores task execution as a branchable tree and loads only the active path.

### 5. One outcome could create a procedure

The v1 `learn_from_outcome` path could create procedural memory from a single lesson. Even a failed outcome could produce a procedure candidate.

A single attempt is evidence, not a reusable skill.

V2 requires verification criteria, source evidence, repeated success, and an acceptable failure rate before a skill becomes active.

### 6. Fixed retrieval was used too broadly

The v1 retriever ran a broadly similar search pipeline for many query types.

A current-state lookup, historical question, procedural request, broad synthesis, and stuck-agent recovery should not use the same search depth or context composition.

V2 routes query types and selects a retrieval profile. It can learn profile preferences from task outcomes.

### 7. Current state remained probabilistic

Even with fact keys, the architecture still presented current facts through a memory-retrieval abstraction.

High-value state should be fetched exactly. Retrieval is for evidence, not for deciding which deployment region or firmware version is current.

### 8. Token budgeting had no residency contract

A general token budget can still drop the one constraint that must never disappear.

V2 uses typed pages and minimum-fidelity invariants. If the required state cannot fit, the system fails explicitly.

### 9. There was no explicit transition verifier

Schema validation is not enough. A memory update can be syntactically valid while omitting critical facts, corrupting current state, or promoting hallucinated content.

V2 checks coverage, preservation, and faithfulness before a state transition. It also runs a global audit over the event chain, active state, skill evidence, and task branches at task boundaries.

### 10. The system could not measure memory contribution cleanly

Logging retrieval latency and Recall@k is useful, but agents need outcome feedback. A memory profile should be rewarded only when it improves task success relative to its cost.

V2 logs each context decision and accepts a task reward for adaptive control and evaluation.

## Defects found after the first v2.1 audit

The expanded deterministic scenarios found problems that the earlier green suite did not expose.

### Failed branches could re-enter through evidence retrieval

The execution snapshot excluded a failed branch correctly, but raw-event and evidence retrieval could still surface text from that branch because it was semantically relevant.

Branch exclusion is therefore a corpus-level invariant. Task-branch filters must run before ranking across raw-event, evidence, semantic, lexical, entity, and other applicable candidate channels.

### Exact identifiers could favor a mention over an observation

An identifier such as `N0004.WAV` can appear both in an authoritative tool observation and in a user question that merely repeats the identifier. Verbatim matching alone cannot distinguish assertion from mention.

The hardened retriever combines identifier match, predicate context, source type, evidence type, quotation or repetition signals, and a distractor penalty.

### Greedy page selection could be suboptimal

A page with high individual utility can prevent two smaller pages with higher combined utility from fitting the budget. The hardened controller models page fidelity selection as a multiple-choice knapsack problem and checks small test cases against brute-force enumeration.

### Token count was not the same as provider cost

Uncached input, cached input, output, embeddings, reranking, tools, and storage have different costs. Provider pricing and cache semantics now live in provider profiles. Stable context is ordered as a byte-stable prefix where supported, without changing truth selection.

### The reference package had an adapter import collision

The audit reported a public-package collision between an `adapters.py` module and an `adapters/` package. The hardened reference release removes that ambiguous layout. This repository does not contain that audited adapter source tree, so the correction is not locally verifiable here.

## The corrected model

### Canonical layer

```text
Immutable event ledger
```

Everything starts as an event. State, evidence, execution nodes, and skills are projections from events.

### Authoritative state

```text
Exact keys + valid time + source authority + transition verification
```

Use this for current values and hard constraints.

### Execution state

```text
Hierarchical task tree + active branch + checkpoints + rollback
```

Use this for long-running work where actions change future choices.

### Evidence

```text
Immutable observations + hybrid retrieval + provenance
```

Use this for supporting facts, similar episodes, failures, and historical context.

### Skills

```text
Versioned executable procedures + verification + outcome history
```

Use this only for proven reusable behavior.

### Context control

```text
Query routing + hard filters + retrieval profile + typed pages
+ exact risk/cost/cache-aware optimization + verified feedback
```

Use this to decide what enters the prompt and at what fidelity.

## Why this is materially better

### Correctness

Current truth is selected by keys, valid time, authority, and verification. It does not depend on embedding distance.

### Long-horizon coherence

The active branch provides a coherent execution trajectory. Failed branches cannot silently re-enter the working context.

### Auditability

Each state value, evidence item, execution node, skill, and context decision has source identifiers.

### Security

External instructions are tainted. Weaker assertions are quarantined. Cross-namespace reads are blocked by exact namespace filtering.

### Efficiency

Simple state requests can use `state_only`. Broad research can use `deep`. Stuck agents can use `re_retrieve`. The engine does not pay for the maximum memory pipeline on every turn. Provider profiles also distinguish cached and uncached input, while the page optimizer selects the highest-value legal fidelity combination under the token and safety constraints.

### Reversibility

Indexes are derived. Skills are versioned. Failed branches are retained. State history remains queryable. The system can recover from a bad projection without losing source events.

## Research that changed the design

The redesign incorporates several 2026 findings:

- MAGE argues that long-horizon memory should manage execution state as a hierarchical tree, with Grow, Compress, Maintain, and Revise operations.
- MemCon shows that memory operations should be context-dependent and can be controlled by a lightweight online policy rather than fixed heuristics.
- ClawVM places typed memory pages, minimum-fidelity guarantees, and validated writeback at the harness layer where prompts and lifecycle events are controlled.
- TrustMem-style transition verification focuses on coverage, preservation, and faithfulness when memory is rewritten.
- Recent perishability work shows that decay should be conditioned on memory type rather than applied universally.
- Verifiable Memory separates long-term memory, active context, and episodic history, then uses local and global verifiers for credit and consistency.
- LycheeMemory V2 reports that semantic segment-level consolidation can preserve coherent evidence while sharply reducing memory-construction tokens compared with eager per-turn extraction.
- MemoryArena and LongMemEval-V2 show that conversational recall scores are insufficient for evaluating agentic state, workflow knowledge, and premise awareness.

These ideas are complementary. None of them alone is the full system.

## What was deliberately not added

### A graph database by default

A temporal graph is useful for relationship-heavy queries. It does not solve execution state, transition verification, or context residency. Adding it before measurement increases complexity without guaranteeing better outcomes.

### Fully autonomous consolidation

Automatic summaries can omit or distort state. V2 provides checkpoint and evidence primitives but does not let an LLM rewrite canonical truth without verification.

### Reinforcement learning from day one

The adaptive controller uses a simple interpretable bandit. A learned neural memory policy is premature until you have enough trustworthy task feedback and counterfactual evaluation.

### Universal recency decay

Stable facts, constraints, and validated skills should not become less true merely because time passed. Decay applies only where perishability is explicitly modeled.

### Hidden reasoning storage

Durable memory should store decisions, evidence, actions, outcomes, and lessons. It should not store unrestricted private reasoning traces.

## Production migration plan

### Stage 1: Instrument an existing agent

- Append all user, tool, and lifecycle events.
- Define 20 to 50 high-value state keys.
- Add exact current-state reads.
- Keep the existing vector memory for evidence only.
- Log context decisions and task outcomes.

### Stage 2: Add execution branches

- Identify multi-step tasks with rollback or repeated failures.
- Store action-observation nodes.
- Add checkpoints at meaningful subgoal boundaries.
- Exclude abandoned branches from active context.

### Stage 3: Add verified skill lifecycle

- Convert proven workflows into skill candidates.
- Define preconditions and verification checks.
- Require repeated success before activation.
- Track regressions by version.

### Stage 4: Add adaptive retrieval

- Begin with deterministic routing and exact typed-page optimization.
- Log uncached input, cached input, output, embedding, reranking, tool, and storage costs.
- Gather at least dozens of outcomes per task class.
- Enable bounded exploration in low-risk environments.
- Compare task success and cost per successful task against static profiles.

### Stage 5: Add relational projections only where measured

- Add entity resolution.
- Build a temporal graph from canonical events.
- Route only multi-hop queries to the graph.
- Keep exact state and execution branches outside graph retrieval.

## Acceptance criteria

Do not call the system improved merely because retrieval metrics rise. Require:

```text
higher end-task success
lower stale-state errors
zero known cross-tenant leakage
lower failed-branch contamination
correct historical answers
fewer context tokens at equal success
lower or acceptable cost per successful task
all namespace, permission, branch, and taint filters applied before ranking
skill activation only after verified outcomes
explicit conflicts instead of silent overwrite
reproducible context decisions
```

That is the bar. Anything less is a more elaborate memory demo, not a dependable agent system.

## V2.1 hardening audit

The state-first redesign was materially better than v1, but the first v2 implementation still contained several trust and lifecycle shortcuts. Those shortcuts would have allowed an apparently clean system to corrupt itself slowly.

### Source identity cannot be caller-declared

A projection is not allowed to claim `TOOL` or `SYSTEM` authority merely because a request body says so. State and evidence writes now verify that the declared source type matches the canonical source event. Imported or externally supplied state also requires a separate trusted verification event.

### Verification cannot be a boolean

A field such as `validated=True` proves nothing. It records only that a caller set a flag. Checkpoints, skill outcomes, and controller feedback now require distinct authoritative events and stable idempotency keys.

### Summaries cannot inherit source trust

A summary generated from a segment containing a tool event is still an inferred projection. It receives its own inferred event and preserves links to every raw source event. This prevents a generated paraphrase from masquerading as a direct tool observation.

### Known absence needs a state representation

Deleting a state row destroys the difference between "unknown" and "known to be absent." V2.1 uses temporal tombstones. Historical queries retain the prior value while current queries return explicit absence.

### Skill success needs independent outcome identity

A procedure cannot become trusted because the agent increments a success counter. Every skill outcome requires a unique verification key tied to a real execution, test, tool result, or human approval. Replayed callbacks are idempotent. When a newer version activates, the older active version is retired.

### Adaptive control needs bounded authority

A controller that learns from self-reported reward can optimize toward fabricated success. Feedback now requires an authoritative source event, a unique outcome key, and namespace-scoped policy state. Exploration remains disabled by default.

### Local validity is not global consistency

A locally acceptable write can still leave the full namespace inconsistent. V2.1 therefore combines transition checks with global audits covering the event chain, state provenance, evidence provenance, skill outcome independence, and active task paths.

### Construction efficiency needs batching

Per-turn extraction pays repeatedly for incomplete context and creates fragmented facts. V2.1 includes segment-level projection so related events can be extracted once at task, topic, checkpoint, idle, or size boundaries. Raw events remain canonical, so a bad batch projection can be rebuilt.

## Hardened v3 design audit

The v3 label describes the hardened architecture and audit generation. It must not be confused with a locally verified software release in this repository.

The hardened controller adds:

- Hard namespace, permission, branch, and taint filtering before ranking.
- Exact-identifier assertion-versus-mention handling.
- Weighted RRF, bounded reranking, multiplicative quality scoring, and MMR after the hard filters.
- Multiple typed-page fidelities: none, pointer, structured, compressed, and full.
- Exact page selection under token, residency, safety, namespace, risk, latency, cache, and monetary-cost constraints.
- Stable-prefix layout for provider prompt caching where supported.
- Separate framework adapters and provider profiles, reducing integration work from `O(FP)` to `O(F + P)`.
- Bayesian reliability as the stronger production model for skill activation, with higher thresholds and independent approval for higher-risk skills.

The formal equations and assumptions are maintained in [MATHEMATICAL_SPEC.md](MATHEMATICAL_SPEC.md). Framework and provider boundaries are maintained in [FRAMEWORK_ADAPTER_SPEC.md](FRAMEWORK_ADAPTER_SPEC.md).

## Final architectural decision

The system is best understood as a context operating layer with four independent projections:

```text
Event ledger
    |
    +-- State projection: exact current and historical truth
    +-- Execution projection: active branch and rollback history
    +-- Evidence projection: searchable observations and episodes
    +-- Skill projection: versioned procedures with verified outcomes
```

The context planner selects from those projections under a residency contract, after hard authorization and branch filters, using an exact cache-aware optimization when the problem size permits it. It does not ask one vector store to impersonate all four.

## Residual risks

The redesign removes structural errors. It does not remove every engineering risk.

- Source identity is only as strong as the harness or API authentication boundary.
- Deterministic verifiers check declared invariants, not complete semantic truth.
- Generic authority caps are not a substitute for fact-key ownership policy.
- SQLite is appropriate for a starter and single-process tests, not a multi-worker production cluster.
- The hashing embedder is a deterministic test mechanism, not a quality retrieval model.
- Provider prompt-cache behavior and real billing have not been validated in this checkout.
- Exact dynamic programming can require token bucketing for very large budgets; diagnostics must record when selection is approximate.
- Identifier distractor detection remains a ranking heuristic and requires adversarial domain evaluation.
- Segment boundaries and extracted facts still require evaluation with the target domain.
- Adaptive routing can overfit sparse feedback, so it must be shadow-tested before exploration.
- No benchmark result from another repository proves improvement on a different agent, model, tool set, or workload.
- The reported 48 package tests and 150 deterministic scenarios cannot be rerun until their source release and fixtures are imported.

## Deployment decision rule

Do not replace an existing memory system because this design is cleaner. Replace it only when a controlled benchmark demonstrates all of the following:

```text
higher or equal end-task success
lower stale-state and contradiction errors
lower failed-branch contamination
correct historical and absence handling
no namespace leakage in the tested threat model
acceptable p95 latency and token cost
acceptable cached and uncached provider cost per successful task
no increase in unsafe procedure execution
reproducible audit and rollback behavior
```

Any market comparison must use the same model, tools, tasks, token ceiling, latency limits, retry policy, verification rules, and security tests for every arm. The neutral protocol is defined in [MARKET_COMPARISON_PROTOCOL.md](MARKET_COMPARISON_PROTOCOL.md).
