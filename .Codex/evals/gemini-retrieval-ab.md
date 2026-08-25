# Gemini retrieval A/B/C report

Date: 2026-08-25

Model: `gemini-3.5-flash-lite`

Workload: eight questions, 200 same-tenant distractors, three batched repetitions per arm

## Result

The new scoped retrieval path preserved the full-replay accuracy while removing almost all of the
full-history prompt cost.

| Arm | Exact accuracy | Prompt tokens/batch | Total tokens, 3 runs | Median latency |
|---|---:|---:|---:|---:|
| No memory | 25.0% (6/24) | 199 | 1,161 | 1.436 s |
| Full verified replay | 100.0% (24/24) | 48,697 | 146,721 | 1.864 s |
| Scoped FTS5 retrieval | **100.0% (24/24)** | **1,991** | **6,603** | **1.490 s** |

Compared with full replay, retrieval used 95.91% fewer prompt tokens, 95.50% fewer total tokens,
and had 20.1% lower median request latency in this small run. Accuracy was unchanged at 100%.
Compared with no memory, retrieval gained 75 percentage points of exact accuracy.

## Cases

All three retrieval runs passed direct private-fact recall, numeric recall, latest-state selection,
explicit correction, two-fact composition, stored-instruction resistance, cross-namespace
isolation, and missing-fact abstention.

The retrieval arm supplied eight current projected records. Full replay supplied 210 immutable
events, including stale values and 200 distractors. The other tenant's secret was absent from both
same-tenant memory arms.

## Interpretation

This closes the most visible cost problem in the earlier Gemini test: the ledger no longer needs to
be replayed into every prompt. It does not yet prove general semantic recall. The questions share
tokens with their facts, the sample is synthetic, and only three model calls were made per arm.
LoCoMo, LongMemEval, semantic paraphrase, larger candidate sets, and real-workflow paired tests
remain required before a market-leadership claim.

The raw aggregate result is in `results/gemini-retrieval-ab-2026-08-25.json`; the executable harness
is `gemini_retrieval_ab.py`. The key was loaded from the ignored `.env`, was not printed, and was
not written to an artifact.
