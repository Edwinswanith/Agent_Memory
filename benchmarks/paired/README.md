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

The Agent Context arm uses the actual SQLite ledger, current projection, namespace filtering,
retrieval, trust metadata, and source-event provenance in this repository. It does not simulate
deferred bi-temporal or pinned-page features, so the evaluation can expose those gaps rather than
crediting unimplemented behavior.
