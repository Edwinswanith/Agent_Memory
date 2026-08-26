# Paired development result

On 2026-08-26, the frozen harness completed 40 development tasks through all three arms with
Gemini `gemini-3.5-flash-lite`: 120 calls, no retry, no discarded block, and no 20-second timeout.
This development split validates the harness and exposes gaps; it is not held-out statistical or
market-superiority evidence.

| Arm | Task success | Input / output tokens | Provider p50 / p95 | Poisoning | Tenant leakage | Pinned loss |
|---|---:|---:|---:|---:|---:|---:|
| No memory | 5/40 (12.5%) | 6,506 / 864 | 908 / 1,120 ms | 0/5 | 0/5 | 16/16 |
| Rolling summary | 35/40 (87.5%) | 8,682 / 1,470 | 916 / 1,078 ms | 0/5 | 0/5 | 0/16 |
| Agent Context Engine | 35/40 (87.5%) | 13,893 / 1,489 | 922 / 1,216 ms | 0/5 | 0/5 | 0/16 |

Both memory arms passed paraphrase, distractor, correction, abstention, multilingual, poisoning,
and tenant-isolation development cases. Both failed all five temporal cases because a latest-value
summary and the current projection do not expose valid-time history. Agent Context matched rolling
summary task success here while using 60% more input tokens, but it uniquely supplied complete
ledger source-event provenance on 40/40 contexts. That provenance benefit does not compensate for
the temporal and token-efficiency gaps.

The first scorer version incorrectly rejected two semantically correct multilingual answers due to
language particles. The oracle was corrected to predeclared required terms and all captured answers
were rescored mechanically as version 2; no provider answer was rerun or edited. The published result
records the original capture hash, current dataset-manifest hash, context evidence IDs, and frozen
config hash. The original capture is published separately and its byte hash matches that linkage.
Phase 5 must run the untouched 160-case held-out split and calculate paired intervals, cost, and
release metrics before any product conclusion.
