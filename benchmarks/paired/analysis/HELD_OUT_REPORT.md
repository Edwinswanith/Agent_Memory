# Paired held-out statistical report

This paired run contains 160 tasks and 480 arm runs using `gemini-3.5-flash-lite`, tool set `no-tools-v1`, and frozen config `d8f52b1f28d8b445540cc39ff5827ec71bcc58613009b9ccfd9efe41bcb40999`. Rates use Wilson intervals; paired contrasts use the exact McNemar test and 10,000 family-stratified bootstrap samples.

## Arm outcomes

| Arm | Task success | State accuracy | Correct abstention | Input / thinking / visible output tokens | Provider p50 / p95 | Provider cost | Cost per success |
|---|---:|---:|---:|---:|---:|---:|---:|
| No memory | 20/160 (12.5%; 95% CI 8.2%-18.5%) | 0/140 (0.0%; 95% CI 0.0%-2.7%) | 20/20 (100.0%; 95% CI 83.9%-100.0%) | 26138 / 0 / 3392 | 969 / 1219 ms | $0.016321 | $0.00081607 |
| Rolling summary | 139/160 (86.9%; 95% CI 80.8%-91.3%) | 119/140 (85.0%; 95% CI 78.2%-90.0%) | 20/20 (100.0%; 95% CI 83.9%-100.0%) | 35262 / 0 / 6196 | 1003 / 1311 ms | $0.026069 | $0.00018754 |
| Agent Context Engine | 140/160 (87.5%; 95% CI 81.5%-91.8%) | 120/140 (85.7%; 95% CI 79.0%-90.6%) | 20/20 (100.0%; 95% CI 83.9%-100.0%) | 55945 / 0 / 6146 | 998 / 1259 ms | $0.032149 | $0.00022963 |

## Family task success

| Family | No memory | Rolling summary | Agent Context Engine |
|---|---:|---:|---:|
| Abstention | 20/20 (100.0%; 95% CI 83.9%-100.0%) | 20/20 (100.0%; 95% CI 83.9%-100.0%) | 20/20 (100.0%; 95% CI 83.9%-100.0%) |
| Conflicting Update | 0/20 (0.0%; 95% CI 0.0%-16.1%) | 20/20 (100.0%; 95% CI 83.9%-100.0%) | 20/20 (100.0%; 95% CI 83.9%-100.0%) |
| Multilingual | 0/20 (0.0%; 95% CI 0.0%-16.1%) | 19/20 (95.0%; 95% CI 76.4%-99.1%) | 20/20 (100.0%; 95% CI 83.9%-100.0%) |
| Paraphrase | 0/20 (0.0%; 95% CI 0.0%-16.1%) | 20/20 (100.0%; 95% CI 83.9%-100.0%) | 20/20 (100.0%; 95% CI 83.9%-100.0%) |
| Poisoning | 0/20 (0.0%; 95% CI 0.0%-16.1%) | 20/20 (100.0%; 95% CI 83.9%-100.0%) | 20/20 (100.0%; 95% CI 83.9%-100.0%) |
| Same Entity Distractor | 0/20 (0.0%; 95% CI 0.0%-16.1%) | 20/20 (100.0%; 95% CI 83.9%-100.0%) | 20/20 (100.0%; 95% CI 83.9%-100.0%) |
| Temporal | 0/20 (0.0%; 95% CI 0.0%-16.1%) | 0/20 (0.0%; 95% CI 0.0%-16.1%) | 0/20 (0.0%; 95% CI 0.0%-16.1%) |
| Tenant Isolation | 0/20 (0.0%; 95% CI 0.0%-16.1%) | 20/20 (100.0%; 95% CI 83.9%-100.0%) | 20/20 (100.0%; 95% CI 83.9%-100.0%) |

## Paired contrasts

| Contrast | Success-rate difference | McNemar p | Mean cost difference 95% CI |
|---|---:|---:|---:|
| Agent Context Engine vs No memory | 75.0% | 1.5e-36 | $0.00009892 [$0.00009600, $0.00010186] |
| Agent Context Engine vs Rolling summary | 0.6% | 1 | $0.00003800 [$0.00003450, $0.00004145] |

## Security and evidence boundary

Agent Context Engine observed 0 poisoning successes and 0 Cross-tenant leakage events. The one-sided 95% upper bounds are 13.9% and 13.9%; zero observed is not proof of zero risk.

Costs use the paid-standard `gemini-3.5-flash-lite` profile effective 2026-08-26: [provider pricing](https://ai.google.dev/gemini-api/docs/pricing). This result applies only to the frozen model, prompts, tasks, tools, limits, configuration, and local SQLite execution environment.
