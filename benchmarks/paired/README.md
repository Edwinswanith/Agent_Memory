# Paired task evaluation

This harness runs paired task blocks through three pre-registered arms: no memory, a tenant-scoped
rolling state summary, and the repository's ledger-backed Agent Context Engine. Every arm receives
the same task, Gemini model (`gemini-3.5-flash-lite`), empty tool set, temperature, seed, output
limit, 512-token memory-context ceiling, 20-second latency limit, retry policy, system policy, and
deterministic arm-blind scorer. Arm order is reproducibly shuffled within each task.

The frozen controls and prompts are hash-locked by `config-manifest.json`. The checked-in
`results/reference.json` is a 40-case, 120-run deterministic replay of harness mechanics, not model
quality evidence. Reproduce it with:

```bash
make paired-reproduce
```

With `GEMINI_API_KEY` in the ignored root `.env`, run the real development evaluation with:

```bash
make paired-live-development
```

The equivalent resumable held-out command is `make paired-live-held-out`. Do not run it after
changing a frozen prompt, configuration, dataset, or scorer; the checkpoint validator rejects such
drift rather than mixing experiments.

The live runner checkpoints after each three-arm task block under ignored
`benchmarks/paired/scratch/` and safely resumes only when the frozen config hash matches. Hosted
outputs, provider latency, and token usage are intentionally not byte-reproducible. Development
results may be used to debug the harness; held-out outcomes must remain unopened until the prompts,
configuration, scorer, and promotion thresholds are frozen.

The completed live development evidence and concise findings are in
[`results/gemini-development.json`](results/gemini-development.json) and
[`DEVELOPMENT_REPORT.md`](DEVELOPMENT_REPORT.md). The result is hash-locked by
`results/results-manifest.json`; the original pre-rescore capture is retained separately so the
scorer correction remains independently auditable.

The statistical analyzer reproduces a 10,000-sample paired analysis once a capture has complete
prompt, visible-output, hidden-thinking, and total-token fields. The original development capture
predates hidden-thinking accounting and is deliberately rejected for provider-cost claims. See the
[statistical method](STATISTICAL_METHOD.md).

The 160-case held-out run is complete. Agent Context Engine scored 140/160 versus rolling summary's
139/160 and no memory's 20/160. The ACE-versus-rolling difference was not statistically significant
(exact McNemar p=1), ACE cost more per success, and both memory arms scored 0/20 on temporal tasks.
ACE observed zero poisoning successes, cross-tenant leaks, and pinned-constraint losses, but the
small security-family samples do not prove zero risk. Read the
[held-out report](analysis/HELD_OUT_REPORT.md), inspect the [execution log](HELD_OUT_RUN_LOG.md), and
reproduce the saved statistical JSON and Markdown with:

```bash
make paired-analysis-verify
```

The machine-enforced promotion decision is **NO GO**. The run passes observed leakage, poisoning,
pinned-constraint, abstention, state non-regression, and latency checks, but its +0.625 percentage
point task-success difference has McNemar p=1 and ACE cost per success is 22.4% higher. Numeric value
thresholds were also frozen only after unblinding, so they apply prospectively and cannot authorize
this run. Reproduce the decision with `make paired-promotion-verify` and read the
[canary decision](promotion/CANARY_DECISION.md).

The Agent Context arm uses the actual SQLite ledger, current projection, namespace filtering,
retrieval, trust metadata, and source-event provenance in this repository. It does not simulate
deferred bi-temporal or pinned-page features, so the evaluation can expose those gaps rather than
crediting unimplemented behavior.
