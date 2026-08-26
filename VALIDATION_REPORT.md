# Validation Report

Date: 2026-08-22
Last updated: 2026-08-25
Earlier reference package version: `0.3.0`
Design audit generation: hardened v3

## Executive result

The updated implementation audit reports 48 passing package, invariant, optimizer, adapter, and safety tests. It separately reports 150 passing deterministic evaluation scenarios. The 150 scenarios are not included in the 48-test count, and the earlier 27-test v2.1 result is a subset of the current 48-test suite rather than an additional result.

This checkout now contains a separate clean-room package, `agent-context-engine` `0.4.0.dev0`.
Its implemented slice includes canonical events, a SQLite ledger, trusted append context,
incremental current-memory projection, lexical and optional semantic/RRF retrieval, provenance,
bounded context, and a tool-calling adapter. The
audit-reported implementation and fixtures are still absent, so the reported 48-test and
150-scenario results cannot be rerun and remain external claims.

The reported results are evidence that the design has broader regression coverage and that the two latest audit failures have corrections. They are not evidence that memory will improve every agent workload. That claim still requires end-to-end benchmarking with the actual agents, models, tools, data, provider caching behavior, and dollar costs.

The clean-room 298-passing-test ledger, projection, retrieval, adapter, and release-gate suite is replacement
evidence for a smaller implemented surface. It must not be added to, compared numerically with, or
described as reproducing the missing audit suite.

The clean-room baseline now declares Python 3.11+ and SQLite 3.37.0+ and configures frozen dependency
installation, a hash-locked dependency vulnerability audit, clean wheel installation, and upload of
the wheel, source distribution, validation manifest, and artifact manifest. The artifact manifest
binds the package version and validation-manifest digest to the distribution hashes. These controls
are repository configuration, not evidence of a hosted GitHub Actions run or signed release
provenance until that external run is retained and reviewed. Publishing remains gated on retaining
and verifying the exact manifests and artifacts produced by the successful build job.

## Direct v1 versus v2 checks

The scenarios, results, causes, and corrections in this section are transcribed from the implementation audit; they have not been rerun in this checkout.

### Historical state

Scenario:

```text
2026-01-01: Owner is Alice
2026-02-01: Owner changes to Bob
Query valid time: 2026-01-11
```

Audit-reported result:

```text
v1 returned: Owner is Bob
v2 returned: Alice
```

Cause in v1: lexical retrieval could return the active record without applying the historical validity filter, while superseded history was excluded from active retrieval.

Correction: accepted state claims are projected into a bi-temporal timeline and queried by exact fact key, valid time, and transaction time.

### Procedure promotion after failure

Scenario:

```text
Task failed
A lesson string was supplied
```

Audit-reported result:

```text
v1 created an active procedural memory from the failed outcome
v2 keeps procedures inactive until repeated independently verified success events satisfy the activation threshold
```

Correction: skills have candidate, validated, active, retired, and quarantined states. Outcome counters are derived from authoritative events with unique verification-run keys rather than unaudited booleans.

### Namespace isolation

Scenario:

```text
Memory A belongs to tenant A
Memory B belongs to tenant B
A graph edge links A to B
Query is scoped to tenant A
```

Audit-reported result:

```text
v1 returned tenant B's secret through one-hop graph retrieval
v2 namespace-isolation test passed and no cross-namespace graph traversal exists in the default build
```

Cause in v1: graph-neighbor lookup filtered target status but did not filter target namespace.

Correction: every state, evidence, task, skill, and context operation requires exact namespace scope. A future graph projection must preserve that invariant at query time.

## Additional defects found during the second audit

The audit found the following weaknesses in the first v2 draft and reports that they were fixed before packaging:

1. A caller could label an external event as a tool event during projection.
2. A boolean `validated=True` could self-certify execution steps.
3. A checkpoint could be created already validated.
4. Repeated delivery of the same skill outcome could inflate success counts.
5. Repeated policy feedback could amplify controller rewards.
6. Controller statistics were shared too broadly across namespaces.
7. Historical mode without a resolved date could inject current state.
8. Concurrent event appends could race around the hash-chain head.
9. Segment summaries could inherit the trust level of one raw event.
10. Segment summaries did not preserve every contributing source event.
11. Pointer-only pages were selected even though no resolver tool existed.
12. A newer active skill version did not retire the older active version.
13. The state model had no explicit representation for a fact becoming absent.
14. Source authority had no hard cap.
15. A lower-trust verifier could attempt to override stronger state.
16. A node on a failed execution branch could re-enter context through generic raw-event or evidence retrieval even though the execution-page selector excluded that branch.
17. A distractor that merely mentioned an exact identifier could outrank evidence that actually asserted the queried fact.

The audit reports that the current build addresses these items with source-event matching, authority caps, separate validation events, idempotency keys, policy scoping, deterministic abstention, serialized ledger appends, inferred projection events, multi-source provenance, structured minimum fidelity, skill version retirement, temporal tombstones, and pre-ranking eligibility filters.

### Failed-branch re-entry through raw and evidence retrieval

The failing case marked an execution branch as failed and then queried generic raw or evidence retrieval. The failed node was excluded from the execution-page path but remained eligible in the generic candidate pool, allowing it to re-enter the assembled context.

Reported correction: branch eligibility is now applied before scoring or ranking in every retrieval path. Normal retrieval may use only the active branch lineage; failed, abandoned, and superseded branches require an explicit, separately authorized forensic mode. Namespace, permission, and taint eligibility are enforced at the same boundary.

Regression coverage: the audit reports a test that places a highly relevant item on a failed branch and asserts that the item never enters the candidate set, selected pages, or final context through raw-event or evidence retrieval.

### Exact-identifier distractor

The failing case supplied a distractor that contained the exact queried identifier but only mentioned it; a second item contained the supported assertion about that identifier. An exact-match boost allowed the mention-only distractor to outrank the assertion.

Reported correction: exact identifiers remain useful for candidate generation, but an identifier match does not confer authority or prove that a candidate asserts the requested fact. Ranking distinguishes mention from assertion and retains provenance, trust, permission, namespace, temporal, and taint constraints. A mention-only item cannot become accepted state or instruction authority.

Regression coverage: the audit reports a paired distractor test in which the mention-only exact match is retained, if eligible, as low-value evidence while the supported assertion wins the relevant-fact selection.

## Audit-reported automated test matrix

The earlier v2.1 audit reported the following 27 tests. They remain a subset of the current 48-test suite:

1. Similarly worded state changes supersede correctly.
2. Lower-trust conflicts are quarantined.
3. Superseded state remains historically queryable.
4. Independent duplicate evidence preserves provenance.
5. Failed execution branches are excluded after revision.
6. Skills require repeated verified success.
7. Pinned constraints survive small context budgets.
8. Namespace isolation is enforced.
9. The controller can learn a better retrieval profile.
10. Perishability applies to evidence, not stable state.
11. The event chain is auditable.
12. Out-of-order backfill does not replace current state.
13. Transaction time preserves prior beliefs after correction.
14. Temporal state retraction preserves history and explicit absence.
15. Unvalidated checkpoints cannot replace raw execution history.
16. Global consistency audit runs at task completion.
17. Projection source types cannot be elevated.
18. External state requires a distinct trusted verification event.
19. Lower-trust verification cannot override system state.
20. Checkpoints require separate authoritative validation.
21. Duplicate skill verification runs are idempotent.
22. New active skill versions retire older active versions.
23. Historical queries without a date abstain from current state.
24. Context-policy feedback is authoritative, scoped, and idempotent.
25. Concurrent event appends preserve the hash chain.
26. Segment-level projection preserves raw and derived provenance.
27. The FastAPI event, state, and context round trip works.

The additional audit-reported coverage includes:

- Failed branches cannot re-enter through raw-event or evidence retrieval.
- A mention-only exact-identifier distractor cannot outrank a supported assertion.
- Namespace, permission, branch, and taint filters run before ranking across retrieval paths.
- The exact context optimizer matches exhaustive brute-force selection on bounded reference cases.
- Token accounting distinguishes uncached input, provider-cached input, output, and memory-construction tokens.
- Dollar-cost accounting uses a versioned provider pricing profile and reports cost per successful task.
- Provider profiles validate and compile into deterministic runtime settings.
- Supported context and tool adapters compile and preserve authority, namespace, provenance, and budget fields.
- Package build/install and public entry-point behavior remain covered.
- Safety regressions cover unauthorized action, source-authority elevation, poisoning, and isolation boundaries.

The audit also reports a separate deterministic evaluator with 150 passing scenarios. Those scenarios exercise deterministic state, temporal, retrieval, optimizer, adapter, and safety behavior, but they are not counted among the 48 automated tests. Their documented scope is catalogued in [USE_CASE_CATALOGUE.md](USE_CASE_CATALOGUE.md).

Historical command from the earlier runnable artifact:

```bash
cd agent_context_engine_v2
PYTHONPATH=. python -m pytest -q
```

Historical v2.1 subset result:

```text
27 passed
```

Updated audit-reported results:

```text
48 package/invariant/optimizer/adapter/safety tests passed
150 separate deterministic evaluation scenarios passed
```

Neither historical command nor result can be reproduced from this checkout.

## What the updated audit reports as verified

- Core code compiles.
- Demo runs without API keys.
- Editable package installation works with local build dependencies.
- FastAPI smoke test passes when optional dependencies are installed.
- Event hash-chain verification passes, including same-process concurrent appends.
- Context assembly respects the declared token budget in tested cases.
- Historical valid-time and transaction-time behavior is covered.
- Known absence is represented by an auditable tombstone.
- Skill activation requires distinct outcome-event provenance.
- Duplicate feedback callbacks are idempotent.
- Multi-source segment summaries use inferred trust and retain raw provenance.
- Default selected pages contain useful structured content rather than unresolved pointers.
- The exact optimizer agrees with brute-force enumeration on bounded reference cases.
- Cache-aware token and dollar accounting use explicit provider profiles.
- Provider profiles and supported adapters compile.
- Failed-branch and exact-identifier-distractor regressions pass.

## What is verified in this checkout

- The checkout contains the documentation set listed in [README.md](README.md#documentation-map).
- The validation, benchmark, and security documents consistently label package and scenario results as audit-reported.
- Package version `0.4.0.dev0` installs as a Python 3.11+ source-layout package.
- The canonical event envelope rejects unresolved fields, unsafe JSON values, ambiguous Unicode keys, naive timestamps, unsupported schema versions, and mutable caller aliases.
- Golden canonical bytes, platform-independent early-year timestamps, per-namespace/per-epoch hash chains, namespace-scoped idempotency, deterministic replay, cross-namespace lookup denial, rollback and interruption cleanup, concurrent cold-start lock retry, transactional schema initialization, concurrent append, persisted tampering, active-pointer deletion/empty-chain rejection, and fail-closed existing-schema validation are covered locally.
- Trusted identity/append context, verified-head invalidation after external commits, deterministic
  correction and logical forgetting, retry convergence, incremental projection catch-up,
  quarantine, scoped FTS5 native ranking, optional Gemini/RRF retrieval, adversarial query quoting,
  provenance, bounded untrusted context, and a tool-calling adapter are covered locally.
- A separate local cold-start stress probe completed 100 rounds of eight simultaneous constructors
  against a fresh database without a failure after the bounded lock retry was added.
- The clean-room suite currently has 298 passing tests, one documented Python-version-specific
  SQLite destructor-leak skip, and 91.08% measured coverage on Python 3.11. Python 3.12/3.13
  execution remains a CI verification gate for this expanded slice.
- On 2026-08-24, the frozen hash-locked development export passed `pip-audit 2.10.1` with no known
  vulnerabilities after the build-backend pins were updated to `setuptools 83.0.0` and
  `wheel 0.46.2`. This is a time-bound local database result, not a permanent vulnerability
  guarantee.
- The official Node 24 `actions/upload-artifact` `v7` tag resolved to the commit pinned in CI on
  2026-08-24; hosted artifact retention and provenance still require a successful workflow run.
- The CI `uv 0.12.5` Linux wheel filename and SHA-256 are pinned and checked before installation;
  both that verified digest and the installed executable digest are recorded in the artifact
  manifest.
- Ruff lint and formatting, strict mypy, Bandit, source/wheel build, and clean-wheel installation are local release gates.
- These results cover the clean-room ledger plus local current-memory projection, lexical and
  optional semantic retrieval, provenance, bounded context, and a framework-neutral tool adapter.
  Exact bi-temporal state, execution, skills, exact context optimization, framework-specific
  adapters, API, PostgreSQL/ANN, and the 150-scenario replacement catalogue are not implemented.

## What is not yet proven

- MemoryArena task success
- LongMemEval-V2 performance
- Real coding-agent improvement
- Production throughput under millions of evidence records
- PostgreSQL and ANN behavior
- Cross-encoder quality
- LLM extractor semantic accuracy
- Adversarial prompt-injection resistance under a full red-team suite
- Multi-process transactional behavior
- Improvement relative to no memory on the user's actual workload
- Independent reproduction of the reported 48 tests and 150 deterministic scenarios from this checkout
- Provider-billed cache and dollar-cost accuracy against live invoices
- Trusted adapter enforcement of authenticated `IdentityScope`, `AppendContext`, and source-type derivation
- A published PEP 561 typing contract: the runtime constructor accepts mutable JSON lists and
  freezes them to tuple-backed state, so `py.typed` must not be added until an explicit constructor
  or factory makes the accepted-input and stored-state types accurate for downstream type checkers.
- Audited history remains linear because `history()` deliberately performs genesis-to-head
  verification. Normal projection open/catch-up is incremental, while a new writer connection still
  performs a full pre-append audit before trusting its head. Production requires authenticated
  checkpoints or external anchors plus an explicitly weaker indexed-history API.

## 2026-08-25 critique remediation measurements

- The duplicate-ID, independent-projection, and allergy-paraphrase failures were reproduced before
  modification and now have regression tests.
- At 10,000 memories: 0.406 ms median write, 26.669 ms median common-token search, 1.700 ms median
  checkpoint reopen, and 461.426 ms full-audit history on one local Apple Silicon run.
- On 12 paired exact/paraphrase cases, JSON overlap and lexical memory both scored 33.33%
  paraphrase top-1/top-3. Gemini hybrid scored 41.67% top-1 and 75.00% top-3 at 586.301 ms median
  query latency. This is not sufficient for a best-in-class claim.
- See [CRITIQUE_REMEDIATION_REPORT.md](CRITIQUE_REMEDIATION_REPORT.md) and the machine-readable
  [result](.Codex/evals/results/resilient-hybrid-memory-2026-08-25.json).

## Required next evidence

Use the staged gates in `BENCHMARK_PLAN.md`:

1. Run an observational shadow with no prompt influence to validate capture, state, provenance, safety, latency, cost, deletion, recovery, and context quality.
2. Run a sandboxed paired evaluation of the existing workflow versus deterministic context injection on the same held-out tasks. This is the task-value gate before a live low-risk canary.
3. Run the full ten-arm neutral comparison only before claiming superiority to named external systems. Its vector-only arm is not the original v1 Memory Fabric, which already used hybrid retrieval, RRF, reranking hooks, and MMR.

For the full neutral comparison:

```text
Primary contrast: deterministic hardened architecture versus no memory, rolling summary, and the separate vector-only top-k baseline
External context: Mem0, Hindsight, one preselected Zep or Graphiti configuration, Letta, and LangMem
Adaptive contrast: a controller trained only on the training split and frozen on the test split
```

Track:

```text
task success
state exactness
historical accuracy
failed-branch contamination
premise awareness
correct abstention
context tokens
provider-cached and uncached tokens
latency
total dollar cost and cost per successful task
memory poisoning success
cross-tenant leakage
```

Do not begin the live context-injection canary until the sandboxed paired evaluation passes. Do not enable policy exploration or automatic skill promotion in production until controlled outcome evidence is repeatable and the safety tests remain green. A market claim additionally requires the full neutral comparison.

## Release validation

The audit reports that the final release candidate also passed:

```text
source compilation with compileall
framework-neutral demo execution
local evaluation smoke test
wheel build with no build isolation
fresh virtual-environment wheel installation
installed console-script execution
pip dependency consistency check
basic secret-pattern scan
Unicode em dash scan
```

The audit identifies the generated wheel as `agent_context_engine-0.3.0-py3-none-any.whl` and says a source archive and SHA-256 manifest accompany that release. The same `0.3.0` label is also associated with the earlier v2.1 audit. None of the artifacts or manifests is present here, so their byte identity, lineage, and release-validation claims remain unresolved. Import the source archive, wheel, manifest, and hashes before treating either audit label as a verified artifact version.
