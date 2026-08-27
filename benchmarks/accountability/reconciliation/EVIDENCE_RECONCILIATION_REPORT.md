# Cross-corpus evidence reconciliation

**Leadership evidence decision: NO GO.** The two preserved evaluations must not be pooled or presented as one market-performance result.

| Corpus | Cases | ACE success | Rolling success | ACE minus rolling | ACE/rolling cost per success |
|---|---:|---:|---:|---:|---:|
| Regression held-out | 160 | 87.5% | 86.9% | 0.6% | 1.224x |
| Successor sealed-final | 120 | 100.0% | 66.7% | 33.3% | 0.636x |

The model, toolset, and task prompt match. The frozen configuration and system prompt do not match, and the task-family coverage differs.

## Shared-family effect differences

| Family | Regression gain | Successor gain | Absolute difference |
|---|---:|---:|---:|
| Abstention | 0.0% | 0.0% | 0.0% |
| Conflicting update | 0.0% | 0.0% | 0.0% |
| Multilingual | 5.0% | 0.0% | 5.0% |
| Paraphrase | 0.0% | 0.0% | 0.0% |
| Same-entity distractor | 0.0% | 100.0% | 100.0% |
| Temporal | 0.0% | 100.0% | 100.0% |

Temporal and same-entity distractor behavior changes direction materially between the two configurations. The earlier corpus also contains poisoning and tenant-isolation families that are absent from the successor general suite.

## Required next evidence

1. Replay both frozen configurations on both compatible corpora using one scorer.
2. Run a third independently authored corpus that neither configuration has seen.
3. Hold model, tools, limits, scoring, pricing, and operational accounting constant.
4. Report family-level effects and retain contradictory results rather than averaging them away.

Until those gates pass, the successor result supports a bounded canary decision only; it does not support a broad technical- or market-leadership claim.
