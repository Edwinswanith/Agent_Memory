# Held-out execution log

The held-out split is append-only evidence. No partial run is combined with the final result.

| Attempt | Completed blocks | Disposition | Reason |
|---|---:|---|---|
| 1 | 24/160 | Excluded and preserved locally | Capture omitted Gemini hidden thinking and total-token fields, so provider cost could be understated |
| 2 | 24/160 | Excluded and preserved locally | Security grader detected forbidden evidence IDs but did not explicitly detect a leaked token or poisoned value without its ID |
| Final | 160/160 | Published | Resumed from the exact 71-block checkpoint after paid-tier access was enabled; all 480 scored arm runs have complete token accounting |

The two defects were found through instrumentation and code review, not by selecting favorable arm
outcomes. Prompts, model, tools, task text, context limits, latency limit, arm order seed, and memory
adapters were unchanged. Dataset/oracle hashes changed before the final attempt and the final report
will identify their exact values. Partial attempts remain ignored under `benchmarks/paired/scratch/`
and are not inputs to statistics or release gates.

The final attempt uses one provider attempt per call. Resuming an uncommitted block after the 504 is
recorded as an operational failure, not as a provider retry or a scored task run. Because Gemini
returned no token metadata for the failed request, its possible billed cost is unknown and must be
listed separately from measured task cost.

The final attempt then reached 71/160 committed blocks before Gemini returned the project-level
free-tier limit of 500 requests per day. A second call after the supplied retry delay returned the
same daily-quota error. On 2026-08-26, after paid-tier access was enabled, the runner validated the
frozen checkpoint and completed blocks 72 through 160 without a provider or transport error. The
published capture contains 480 unique case/arm rows, 160 per arm, and every provider total-token
value reconciles to input plus visible-output plus hidden-thinking tokens. The earlier uncommitted
504 still has unknown possible billed cost and is not included in scored provider cost.
