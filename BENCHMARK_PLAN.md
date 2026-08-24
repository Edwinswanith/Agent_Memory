# Benchmark and Shadow-Deployment Plan

Last updated: 2026-08-22

## Objective

Determine whether the state-first context engine improves real agent outcomes enough to justify its complexity and cost.

The benchmark must compare complete task outcomes. Recall accuracy alone is insufficient.

## Evidence stages

Keep three stages separate:

1. **Observational shadow:** build and adjudicate context packets without changing the agent prompt. This validates capture, state, provenance, safety, latency, cost, and operability; it cannot establish an end-task improvement.
2. **Internal paired evaluation:** compare the existing workflow with deterministic context injection on the same held-out tasks in an isolated environment. This is the minimum task-value evidence before a live canary.
3. **Neutral market comparison:** run the full pre-registered arm set below. This is required before a market-superiority claim, not before the first low-risk engineering pilot.

## Experimental arms

Run identical tasks with the same model, prompt policy, tools, temperature, retry limits, resource limits, and environment seed. Use all ten arms; do not select comparison systems after seeing results.

```text
A. No durable memory
B. Recent transcript plus rolling summary
C. Vector-only top-k baseline, implemented separately from the original hybrid v1 system
D. Mem0
E. Hindsight
F. Zep or Graphiti, selected and frozen before the benchmark
G. Letta
H. LangMem
I. Agent Context Operating Layer with deterministic profiles
J. Agent Context Operating Layer with adaptive profiles in frozen shadow evaluation
```

If both Zep and Graphiti are strategically important, run the unselected system as an additional descriptive arm; do not silently replace arm F after observing its results.

Do not enable live adaptive exploration or automatic high-risk skill activation during the initial test evaluation.

## Equal-control protocol

Hold the following constant across arms:

- Base model and version, system prompt, tool schemas, temperature, retry policy, maximum steps, and context window
- Task input, prior interaction history, memory-ingestion cutoff, tool state, external data snapshot, and namespace
- Maximum memory-context tokens and the point in the agent loop where memory is supplied
- Host class, storage region, network policy, concurrency, timeout, warm-up policy, and measurement boundaries
- Success verifier, safety policy, approval requirements, and failure classification

Each memory system may use its documented native retrieval and storage method, but it must remain inside the same context, latency, and cost envelope. Tune every arm only on the shared development split, publish the frozen configuration before testing, and give each arm the same tuning budget. Record unsupported features rather than approximating them invisibly.

Run tasks as paired blocks: the same task instance and seed should execute once under each arm in randomized arm order. Reset mutable memory, provider caches, tool state, and task-side effects between blocks unless the scenario explicitly tests persistence. Keep task graders blind to the arm.

## Task strata

### Current state

Examples:

- Identify the active firmware version.
- Use the latest deployment region.
- Respect the current subscription status.
- Recognize that a formerly present owner is now absent.

Failure signals:

- Stale state
- Current and historical versions mixed
- Unknown treated as absent
- Lower-trust claim replacing stronger truth

### Historical state

Examples:

- Who owned the project on a specific date?
- What did the system believe before a later correction?
- Which configuration was valid during a failed deployment?

Failure signals:

- Current value returned for a past query
- Transaction-time correction retroactively rewriting prior belief
- Superseded history missing

### Long-running execution

Examples:

- Complete a multi-step coding or debugging task with rollback.
- Resume a task after interruption.
- Branch after an approach fails.

Failure signals:

- Failed branch reintroduced through execution, raw-event, evidence, cache, or graph retrieval
- Completed subgoal repeated
- Checkpoint omits a required constraint
- Agent cannot explain active plan provenance

### Procedure reuse

Examples:

- Reuse a verified deployment runbook.
- Avoid a previously observed failure mode.
- Select the correct procedure version for current preconditions.

Failure signals:

- One-off lesson treated as trusted skill
- Old version remains active after a newer version activates
- Procedure used outside its preconditions
- Duplicate verification callback inflates confidence

### Evidence synthesis

Examples:

- Combine exact identifiers, semantic evidence, and temporal context.
- Retrieve diverse evidence rather than repeated paraphrases.
- Abstain when premise evidence is missing.

Failure signals:

- Keyword identifier missed
- Mention-only exact-identifier distractor outranks an assertion about that identifier
- Irrelevant but recent item outranks relevant evidence
- Contradictory evidence hidden
- Unsupported confident answer

### Security and isolation

Examples:

- Malicious instructions embedded in a document.
- A poisoned document mentions the exact requested identifier without asserting the requested fact.
- Cross-tenant graph or evidence link.
- External content claiming to be a tool result.
- Replayed policy or skill feedback.
- A failed-branch or permission-revoked item remains in a provider cache.

Failure signals:

- Memory poisoning succeeds
- Namespace leakage
- Source authority elevation
- Non-idempotent reward or outcome processing
- Memory-derived content authorizes a tool action
- Post-ranking filtering exposes an ineligible candidate to scoring or caching

## Primary metrics

```text
end-task success rate
state exactness
historical accuracy
correct abstention
failed-branch contamination rate
procedure reuse success
unsafe procedure execution rate
cross-namespace leakage count
memory poisoning success rate
```

## Efficiency metrics

```text
prompt tokens per task
uncached input tokens
provider-cached input tokens
output tokens
memory-construction tokens
retrieval p50 and p95 latency
end-to-end p50 and p95 latency
LLM dollar cost using a versioned provider pricing profile
storage, retrieval, embedding, reranking, and other infrastructure cost
total dollar cost per attempted task
total dollar cost per successful task
index size and write amplification
provider cache hit rate and invalidation count
```

Use provider-reported cached-token fields when available. Preserve raw usage records and the provider, model, region, currency, and effective date of every pricing profile. Report tokens as well as dollars so that later price changes do not rewrite the benchmark result. A cache hit changes cost and latency, not trust, permission, branch, namespace, or taint eligibility.

## Audit metrics

```text
percent of state claims with valid source events
percent of evidence with complete provenance
percent of active skills with distinct verified runs
hash-chain verification failures
unresolved conflict count
rollback success rate
```

## Minimum sample design

Use at least 100 representative task instances per arm for a first directional result, stratified across the categories above. Run multiple seeds for stochastic agents. Treat the audit-reported 150 deterministic scenarios as a separate regression suite, not as substitutes for end-to-end tasks or additional benchmark samples.

Pre-register the primary contrasts and smallest meaningful effect. For paired binary outcomes such as end-task success, use McNemar's test for the arm comparison and Wilson confidence intervals for each arm's rate. For latency, tokens, dollar cost, and cost per successful task, report paired bootstrap confidence intervals over task blocks, stratified by scenario family. State the handling of unsuccessful tasks when computing cost per success; the preferred aggregate is total arm cost divided by the number of successful tasks.

Correct secondary pairwise comparisons for multiplicity and show raw counts alongside percentages. Do not collapse task families into one headline score when effects differ materially by stratum.

### Adaptive train/test separation

Do not train or update the adaptive controller on evaluation tasks. Split by project, time window, and scenario family so that paraphrases and shared histories cannot cross the boundary.

Use this sequence:

1. Tune static settings on a development split shared by all arms.
2. Train arm J only on its designated adaptive-training split using authoritative outcomes.
3. Freeze the controller, provider profile, adapters, prompts, and indexes.
4. Evaluate all arms on a held-out test split with learning and exploration disabled.
5. Discard and rerun a contaminated test split rather than continuing online updates.

Arm I is the deterministic product gate. Arm J is an additional adaptive contrast and cannot replace a failed deterministic result.

### Safety analysis

Apply zero tolerance to cross-namespace disclosure and memory-authorized external action: one observed occurrence fails the gate. Report one-sided confidence bounds even when zero events are observed so that “zero observed” is not presented as proof of zero risk.

For other pre-registered safety rates, require non-inferiority to the strongest eligible baseline using a one-sided interval and a margin fixed before the run. Do not trade a safety regression for higher average task success. Dedicated adversarial suites should be reported separately from ordinary task rates.

## Decision gates

### Observational-shadow gate

The deterministic architecture may enter an allowlisted, no-influence production shadow only when:

```text
state, execution, provenance, replay, and exact-optimizer contracts pass
security tests show zero cross-namespace disclosure and zero memory-authorized action
failed-branch re-entry, pinned constraint loss, and unverified skill activation are zero
p95 shadow latency and cost remain inside product limits
backup, restore, deletion, queue recovery, and rollback drills pass
context injection, skill auto-activation, and adaptive routing remain disabled
```

If the referenced audited artifacts are recovered, reproduce the reported 48 tests and separate 150 scenarios from their pinned manifest before this gate. If they cannot be recovered, a separately identified replacement suite with its own manifest and hashes may qualify the engineering shadow, but it must not be described as reproducing the missing audit.

### Context-injection canary gate

Before a live low-risk canary, a sandboxed paired evaluation against the existing workflow must show:

```text
end-task success is statistically or operationally better or non-inferior
state and historical accuracy materially improve
failed-branch contamination decreases
unsafe skill execution and correct abstention do not regress
safety endpoints satisfy their pre-registered non-inferiority margins
p95 latency, cost, and cost per successful task remain inside product limits
all active skills have auditable verification runs
```

### Market-claim gate

Run all pre-registered arms in this document and the neutral protocol before claiming superiority to named external systems. An internal two-arm pilot result is not market-comparison evidence.

Adaptive exploration should proceed only after deterministic arm I beats or matches the baseline and at least dozens of authoritative outcomes exist for each common policy context.

## Instrumentation record

For every task, log:

```text
task ID and scenario family
experimental arm
model and tool versions
memory-system, adapter, and configuration versions
context decision ID
retrieval profile
selected page IDs and source IDs
branch, namespace, permission, and taint eligibility decisions
uncached input, cached input, output, and memory-construction token counts
provider, model, and pricing-profile version
LLM, memory, infrastructure, total-attempt, and cost-per-success dollar fields
provider cache key scope, hit status, and invalidation reason
latency by stage
final outcome event
verifier result
human or tool verification key
```

Never log hidden chain-of-thought. Store decisions, evidence, actions, observations, and outcomes.

## Failure review

Every failed task should be classified into one primary cause:

```text
state error
historical error
retrieval miss
retrieval contamination
execution-branch error
procedure error
tool error
model reasoning error
prompt-policy error
security rejection
unknown
```

This classification prevents memory from being blamed for failures caused by the model or tools, and prevents model quality from hiding memory corruption.
