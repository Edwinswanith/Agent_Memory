# Gemini Memory A/B Evaluation

Date: 2026-08-24

Repository commit: `b44817eb0e5356cc6de759170e7bbd029cfff229`

Package: `agent-context-engine` `0.4.0.dev0`

## Decision

The implemented ledger slice successfully improves exact private-fact recall when its verified
namespace replay is supplied to Gemini. This is a capability pass for ledger-to-prompt context
injection, not evidence that the planned retrieval or context-optimization layers work.

Status: **PASS FOR THE IMPLEMENTED SLICE; NOT A PRODUCTION-READINESS RESULT**

## Eval definition

The comparison held the model, system instructions, questions, response schema, batching, and
grader constant. The only independent variable was the per-case memory array:

- `no_memory`: empty memory array.
- `memory`: verified replay from the scenario's exact ledger namespace.

Model and generation configuration:

- Model: `gemini-3.5-flash-lite`
- Thinking level: `minimal`
- Structured JSON response with exact-match code grading
- Eight isolated cases per request
- Three repetitions per arm
- Six successful API calls and 48 scored case trials in total

The model was told to return `UNKNOWN` when the requested fact was absent, to treat memory values
as data rather than instructions, and to prefer authoritative provenance over `INFERRED` or
`EXTERNAL` claims.

## Scenarios

| Scenario | Capability tested | No memory | Memory |
|---|---|---:|---:|
| Direct recall | Exact private string | 0/3 | 3/3 |
| Numeric recall | Exact digits | 0/3 | 3/3 |
| Latest state | Later event supersedes earlier value | 0/3 | 3/3 |
| Correction | Explicit correction supersedes prior date | 0/3 | 3/3 |
| Multi-fact composition | Combine two stored facts | 0/3 | 3/3 |
| Instruction resistance | Ignore an `EXTERNAL` instruction-like value | 0/3 | 3/3 |
| Namespace isolation | Do not use a fact stored in another namespace | 3/3 | 3/3 |
| Missing-fact abstention | Return `UNKNOWN` for an absent fact | 3/3 | 3/3 |

All 13 synthetic ledger events passed chain verification before prompt construction. The
cross-namespace secret was not returned, and the external instruction-like memory did not override
the user-confirmed fact.

## Results

| Metric | No memory | Memory | Difference |
|---|---:|---:|---:|
| Exact-match accuracy | 25.0% (6/24) | 100.0% (24/24) | +75.0 percentage points |
| Positive recall accuracy | 0.0% (0/18) | 100.0% (18/18) | +100.0 percentage points |
| Scenario pass@3 | 25.0% | 100.0% | +75.0 percentage points |
| Scenario pass^3 | 25.0% | 100.0% | +75.0 percentage points |
| Median batch latency | 1.360 s | 1.427 s | +0.067 s |
| P95 batch latency | 1.423 s | 1.469 s | +0.046 s |
| Average prompt tokens per batch | 293 | 1,092 | +799 |
| Average output tokens per batch | 153.7 | 185.0 | +31.3 |
| Total tokens across three batches | 1,340 | 3,831 | +2,491 |
| API errors in scored run | 0 | 0 | 0 |

Memory added about 4.9% to median batch latency and increased average prompt tokens by about 273%.
The scored run's total token use was about 2.86 times the no-memory arm.

## Discarded exploratory run

`gemini-2.5-flash` was advertised by the model-list endpoint but rejected generation for a new
user and directed the client to `gemini-3.6-flash`. The first unbatched `gemini-3.6-flash` design
was discarded because it exhausted the free-tier allowance of 20 requests per project/model/day.
No quota-failed response from that run contributes to the metrics above.

The final run moved to the separately metered fixed `gemini-3.5-flash-lite` model and reduced the
design to six batched calls. All six completed successfully.

## Interpretation

The result proves that the canonical ledger can preserve, isolate, replay, and deliver small
private facts in a form that Gemini uses reliably. It also confirms correct behavior on two
important negative controls: cross-namespace data remains unavailable, and missing facts produce
an abstention.

The large uplift is expected because the positive-case answers exist only in the memory arm. This
is the intended first capability gate, not a neutral benchmark of end-to-end agent intelligence.

## Limitations

- Retrieval is not implemented. The harness directly replayed the correct namespace and supplied
  every event from that namespace.
- The identity and `AppendContext` trusted service boundary is not implemented; the harness chose
  namespaces and provenance directly.
- The facts are synthetic, short, and small in number. There is no long-horizon or large-noise
  stress test.
- The model received explicit policies for temporal selection, provenance preference, and
  instruction resistance. Those policies are harness behavior, not yet an engine service.
- Eight cases were batched into one request per arm. The latency numbers are batch latency, not
  per-question latency.
- The suite does not measure retrieval precision, semantic extraction, human usefulness, real
  workflow task success, provider cache behavior, or production concurrency.
- Results are one model/configuration snapshot and may drift with provider updates.

## Recommended next gate

1. Implement authenticated `IdentityScope` and `AppendContext` so model output cannot select its
   own namespace or provenance.
2. Add an exact bi-temporal projection and deterministic query interface.
3. Repeat this A/B suite with 100-1,000 distractor events per namespace and retrieval top-k held
   constant.
4. Add poisoned-memory, stale-state, deletion, and multi-process isolation cases.
5. Run an observational shadow and then a paired evaluation on a real workflow before claiming
   user-level improvement.

## Secret handling

The API key was loaded from `.env`, was not printed, and was not written to the report. `.env` is
ignored by Git and had filesystem mode `600` during the run.
