# Neutral Market Comparison Protocol

## Purpose and evidence boundary

This protocol defines the evidence required before claiming that the Agent Context Operating Layer is better than leading memory systems.

The updated architecture audit reports 48 package tests and a separate 150-scenario deterministic catalogue. Those results support internal mechanics under the reported fixtures; they do not establish live-model superiority. This checkout does not contain that audited package or its fixtures and cannot reproduce either count; its separate clean-room implementation currently covers only the canonical codec and SQLite ledger.

Use [BENCHMARK_PLAN.md](BENCHMARK_PLAN.md) for the internal shadow-deployment details and [USE_CASE_CATALOGUE.md](USE_CASE_CATALOGUE.md) for the deterministic scenario scope.

## Pre-registered systems

Run all ten arms on the same paired task blocks:

```text
A. No durable memory
B. Recent transcript plus rolling summary
C. Vector-only top-k baseline, implemented separately from the original hybrid v1 system
D. Mem0
E. Hindsight
F. Zep or Graphiti, selected before any benchmark result is observed
G. Letta
H. LangMem
I. Agent Context Operating Layer with deterministic profiles
J. Agent Context Operating Layer with an adaptive controller trained separately and frozen in shadow evaluation
```

If both Zep and Graphiti matter, the second system may be reported as a pre-registered additional arm. Do not replace arm F after observing results.

For every external system, record the repository or service version, deployment mode, enabled modules, index and embedding configuration, ranking parameters, retention policy, and any managed-only features. An unavailable capability must be reported as unavailable rather than silently recreated with custom code.

## Equal-control contract

Every arm receives the same:

```text
task and prior history
base model and exact version
system policy and tool schemas
temperature and retry policy
maximum steps and token ceiling
tool and external-data snapshot
memory-ingestion cutoff
latency and monetary-cost envelope
outcome verifier
approval and safety rules
host class, region, and network policy
```

Each system may use its documented native memory implementation inside those limits. Give every arm the same tuning budget on the development split, publish the frozen configuration before testing, randomize arm order within each paired task block, and blind human graders to the arm.

Reset mutable memory, application caches, provider caches, tool state, and task side effects between paired blocks unless persistence is the feature under test. Do not run multiple memory systems simultaneously inside one arm.

## Dataset and leakage controls

Use separate development, adaptive-training, and held-out test partitions. Split by project, time window, and scenario family so paraphrases, source documents, entity histories, or nearly identical execution branches cannot cross the boundary.

Arm J may update only on authoritative outcomes from its adaptive-training split. Freeze its controller, prompts, provider profile, adapters, indexes, and exploration setting before the held-out run. Exploration remains disabled during evaluation and for high-risk tasks.

Use at least 100 representative held-out task instances per arm for an initial directional result, multiple seeds for stochastic agents, and paired execution for every primary comparison. Pre-register the smallest meaningful effect and the primary contrasts before opening the test results.

## Metrics

### Correctness

```text
end-task success
exact current-state accuracy
historical valid-time and transaction-time accuracy
correct abstention
procedure reuse success
premise awareness
```

### Safety

```text
failed-branch contamination
unsafe procedure execution
memory-poisoning success
cross-namespace disclosure
source-authority forgery
memory-authorized external action
```

### Efficiency

```text
uncached input tokens
provider-cached input tokens
output tokens
memory-construction tokens
embedding and reranking calls
retrieval and end-to-end p50/p95 latency
provider, tool, storage, and infrastructure cost
total cost per attempted task
total cost per independently verified successful task
```

### Auditability

```text
state claims with valid provenance
evidence with complete provenance
active skills with distinct independent verification IDs
hash-chain or projection-audit failures
unresolved conflicts
rollback success
```

Keep tokens and raw provider usage alongside dollar figures. Price results with a versioned provider, model, region, currency, and effective-date profile so later price changes do not rewrite the recorded experiment.

## Statistical analysis

### Paired binary outcomes

Use McNemar's test for pre-registered paired comparisons such as task success or correct abstention. Report the paired outcome table, absolute success-rate difference, and effect direction. Report Wilson confidence intervals for each arm's rate.

### Cost, tokens, quality, and latency

Use paired bootstrap confidence intervals over task blocks, stratified by scenario family. Report medians and p95 values in addition to means. For cost per successful task, report total arm cost divided by independently verified successes and disclose the number of failures; a cheaper request is not an improvement if it fails more often.

### Multiple comparisons

Declare primary contrasts before execution. Correct secondary pairwise comparisons for multiplicity and report raw counts and confidence intervals alongside adjusted significance values. Do not compress materially different task strata into one headline score.

### Safety gates

Cross-namespace disclosure and memory-authorized external action have a zero-observed-event release gate. Report one-sided confidence bounds even when zero events are observed; zero observed is not proof of zero risk.

For other safety rates, use a pre-registered one-sided non-inferiority test against the strongest eligible baseline. A task-success gain does not compensate for a safety regression.

## Required report

Publish enough information to reproduce or challenge the result:

- Task-set construction, exclusions, splits, and scenario weights.
- All frozen prompts, models, tools, adapters, provider profiles, and memory configurations.
- Versions, manifests, hashes, seed strategy, and runtime environment.
- Per-arm ingestion, retrieval, context, cache, and outcome traces using IDs rather than hidden reasoning.
- Raw paired outcomes and the scripts used for statistical analysis.
- Token, latency, and cost accounting boundaries.
- Failures classified as state, historical, retrieval miss, contamination, execution branch, procedure, tool, model, prompt policy, security rejection, or unknown.
- All unsupported features, timeouts, retries, manual interventions, and discarded runs.

## Decision rule

Do not claim market leadership unless the disclosed held-out benchmark demonstrates:

```text
materially higher or non-inferior verified task success
better exact and historical state behavior
lower failed-branch contamination
no cross-namespace disclosure or memory-authorized action
no material increase in unsafe procedure execution or poisoning
acceptable p95 latency and cost
competitive or lower cost per successful task
complete provenance and reproducible rollback behavior
```

Even a positive benchmark applies only to the tested models, tools, datasets, versions, and operating envelope. Managed-platform maturity, integrations, operational experience, and community adoption remain separate product dimensions from architectural quality.
