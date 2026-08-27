# Successor sealed-final evaluation

120 paired tasks and 360 arm runs used frozen model `gemini-3.5-flash-lite` and config `7a062ba10083c21cbe3e3236e3bdb6e111c79d1099075185dfc567c0a952e693`. This sealed result is an input to the preregistered evidence gate; it does not by itself authorize a canary.

| Arm | Task success | Context tokens | End-to-end p95 | Latency failures | Provider cost | Cost per success | Temporal current-state substitutions |
|---|---:|---:|---:|---:|---:|---:|---:|
| No memory | 20/120 (16.7%) | 720 | 5631 ms | 0 | $0.012187 | $0.00060934 | 0/20 |
| Rolling summary | 80/120 (66.7%) | 58990 | 5607 ms | 0 | $0.040033 | $0.00050042 | 20/20 |
| Agent Context Engine | 120/120 (100.0%) | 49972 | 5576 ms | 0 | $0.038210 | $0.00031841 | 0/20 |

ACE minus rolling task success: 33.3%; paired bootstrap 95% CI 33.3% to 33.3%; exact McNemar p=1.82e-12.

Operational capture completed 120 paired blocks. No incomplete block attempts were discarded. No provider timeout outcomes occurred in the published capture.

The six-family general suite does not measure poisoning or tenant attacks. Its safety fields are not promotion evidence; the separate 1,500-case policy evaluation remains the deterministic safety source.

Paired confidence intervals and exact McNemar results are stored in the accompanying machine-readable analysis.
