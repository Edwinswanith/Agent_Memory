# EVAL DEFINITION: successor-live-development-v1

## Capability evals

1. Capture all 120 development tasks through no memory, compact rolling summary, and compact Agent
   Context Engine using the frozen Gemini model, prompts, tools, seed, token ceiling, latency limit,
   and deterministic arm ordering.
2. Checkpoint only complete three-arm task blocks. Published capture records contain no scorer or
   expected fields; scoring begins only after the capture is complete and hashed.
3. Score all 360 runs in a separate pass and reproduce the capture, scored result, 10,000-sample
   paired analysis, concise report, and evidence manifest from one verification command.
4. Measure task success, answer quality, abstention, state and evidence accuracy, provider tokens,
   context tokens, provider cost, cost per success, provider and end-to-end latency, provenance, and
   temporal current-state substitution.
5. Keep the 1,500-case safety-policy evaluation separate. This six-family general suite does not
   claim to measure poisoning or cross-tenant attacks.

## Development acceptance

- All 120 task blocks and 360 runs captured under one frozen configuration.
- Zero partial blocks in the published capture and complete reconciled provider-token accounting.
- Raw capture hash-linked to scored evidence; analysis reproduces byte for byte.
- Failures and discarded attempts remain visible rather than silently removed.
- Outcomes may guide Phase 6 but cannot authorize a canary.
