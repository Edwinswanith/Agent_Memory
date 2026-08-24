# Migration from Agent Memory Fabric v1 and the v2.1 Prototype

## Migration principle

Do not copy v1 records into v2 and call the job complete. V1 mixed state, evidence, execution history, and procedures inside one memory abstraction. Migration must classify and rebuild those records from source events.

The hardened audit adds a second boundary: a v2.1 deployment must not be called hardened merely because its original 27-test suite passes. It must also close corpus-level branch leakage, exact-identifier distractors, context-optimizer, provider-cost, and framework-adapter gaps.

## Mapping

| v1 concept | v2 destination | Migration rule |
|---|---|---|
| raw event | event ledger | Preserve original time, actor, source, and payload |
| working memory | state or active task branch | Decide whether it is a fact or an execution step |
| semantic memory with `fact_key` | state plane | Rebuild valid-time versions by canonical value |
| semantic memory without `fact_key` | evidence plane | Import as evidence, not current truth |
| episodic memory | evidence plane | Preserve outcome and source episode |
| procedural memory | skill candidate | Never import directly as active |
| observation memory | evidence plane | Preserve every independent source event |
| memory link | optional graph projection | Rebuild only after namespace and provenance checks |
| retrieval result | no canonical equivalent | Retrieval output is transient context, not stored truth |
| proof counter | evidence-source links | Recover source identities where possible |
| deletion | retraction or retention deletion | Use tombstone for known absence; hard-delete only by policy |

## Safe migration sequence

1. Freeze v1 writes or establish a change-data-capture boundary.
2. Export raw messages, tool results, memory rows, links, and audit metadata.
3. Append raw events into the v2 ledger before creating any projection.
4. Verify event counts, namespaces, timestamps, and source identities.
5. Identify high-value mutable facts and assign stable `fact_key` values.
6. Reconstruct state versions in valid-time order using canonical values.
7. Use transaction time to preserve when corrections became known.
8. Convert explicit endings into temporal tombstones rather than row deletion.
9. Preserve all supporting event IDs for every state and evidence record.
10. Import observations, failures, episodes, and decisions into the evidence plane.
11. Reconstruct active multi-step tasks as execution trees where source history permits.
12. Mark abandoned or failed paths explicitly rather than deleting them.
13. Import every procedure as a `candidate` with its source evidence.
14. Require new verification runs before any imported skill becomes active.
15. Rebuild lexical and vector indexes from canonical projections.
16. Run local transition verification and a namespace-wide global audit.
17. Run historical, absence, rollback, idempotency, poisoning, and namespace tests.
18. Shadow both systems on identical tasks before moving production reads.
19. Keep a rollback path to v1 until outcome and safety gates are satisfied.
20. Retire v1 only after retention, deletion, and legal-hold behavior is verified.

## Source authority rules

V1 source labels cannot be trusted blindly if they were supplied by model output or request payloads. During import:

- Map direct user events to `USER` only when the identity is known.
- Map actual tool executions to `TOOL` only when a trusted execution log exists.
- Map system lifecycle events to `SYSTEM` only when created by the harness.
- Map assistant claims, summaries, and extracted facts to `INFERRED`.
- Map documents, web pages, emails, and third-party data to `EXTERNAL` or `IMPORTED`.
- Require a separate trusted verification event before external content can alter authoritative state.

## State reconstruction rules

For each `fact_key`:

1. Sort candidate claims by valid time, then transaction time.
2. Normalize values without using embedding similarity to decide equality.
3. Preserve contradictory claims as separate candidates.
4. Select accepted versions using source authority and verification policy.
5. Quarantine unresolved conflicts.
6. Close each accepted version at the next accepted transition.
7. Insert a tombstone when the fact is known to cease without a replacement.
8. Verify both current and historical queries after reconstruction.

## Skill migration rules

An imported procedure must include:

```text
skill key
version
instructions
preconditions
verification criteria
source evidence IDs
risk classification
```

It begins as `candidate`. Activation requires distinct post-migration verification keys from real executions. Replaying the same CI run, user approval, or task ID must not increase the success count.

For destructive, medical, financial, legal, or production operations, use a stricter policy than the starter default. Require independent approval and explicit rollback checks.

## Adaptive policy migration

Do not import v1 retrieval statistics as trusted rewards unless the original outcome provenance is available. Start the v2 controller with deterministic routing. Record authoritative, idempotent outcome events in shadow mode before enabling bounded exploration.

## Upgrade from v2.1 to the hardened design

1. Preserve the event ledger and four projections; they remain the architectural foundation.
2. Inspect the package layout for ambiguous module/package names such as `adapters.py` alongside `adapters/`.
3. Apply namespace, permission, failed-branch, and taint filters to every candidate channel before ranking.
4. Verify that raw events and derived evidence from abandoned branches cannot re-enter active context.
5. Add exact-identifier assertion-versus-mention tests with authoritative observations and quoted or interrogative distractors.
6. Replace greedy page selection with the exact multiple-choice-knapsack optimizer when the configured problem size permits it.
7. Preserve mandatory constraint, conflict, current-state, and active-plan pages at their minimum fidelity.
8. Record when token bucketing or another bounded approximation replaces exact optimization.
9. Add provider profiles for tokenization, limits, uncached and cached input prices, output price, cache semantics, usage parsing, embeddings, and reranking.
10. Arrange stable context before volatile evidence where provider caching supports a byte-stable prefix. Do not alter truth selection to gain cache hits.
11. Separate framework lifecycle adapters from provider profiles and keep only canonical IDs in framework state.
12. Add independent outcome identity and risk-tier policy to skill activation; consider Bayesian reliability for production decisions.
13. Re-run the earlier v2.1 suite, the expanded package suite, optimizer-versus-brute-force cases, adapter compilation, and the deterministic scenario catalogue.
14. Run the hardened engine in shadow mode before it influences prompts or actions.

The updated conversation reports 48 passing package tests plus a separate 150-scenario deterministic catalogue. This checkout's clean-room source implements only the canonical codec and SQLite ledger, so those broader external results remain migration targets rather than locally verified gates.

## Do not migrate blindly

- Do not treat every v1 memory as current truth.
- Do not merge contradictory values because their sentences are similar.
- Do not convert one assistant lesson into an active skill.
- Do not collapse repeated evidence into one unsupported counter.
- Do not expose failed execution branches as current plans.
- Do not filter failed branches only in the execution snapshot; exclude them from all applicable retrieval corpora.
- Do not treat an exact identifier mention as proof that the surrounding text reports the event.
- Do not allow cross-namespace links to bypass tenant filters.
- Do not promote a generated summary to tool-level authority.
- Do not treat missing state as proof of absence.
- Do not hard-delete history when temporal invalidation is sufficient.
- Do not switch production traffic based only on retrieval benchmarks.
- Do not optimize only token count while ignoring provider cache semantics and cost per successful task.
- Do not enable two memory systems simultaneously during a controlled migration comparison.

## Cutover gates

Cut over only when the shadow comparison shows:

```text
state exactness >= existing system
historical accuracy > existing system
failed-branch contamination < existing system
cross-namespace leakage = 0 in the tested suite
procedure activation always has verified run provenance
p95 latency and token cost are within the product budget
provider-aware cached, uncached, and total cost are within budget
exact optimizer matches brute-force results on the validation corpus
end-task success improves or remains equal
rollback and deletion procedures are tested
```

For a market comparison, use the controlled arms and statistical rules in [MARKET_COMPARISON_PROTOCOL.md](MARKET_COMPARISON_PROTOCOL.md). Do not cut over because the architecture appears cleaner on paper.
