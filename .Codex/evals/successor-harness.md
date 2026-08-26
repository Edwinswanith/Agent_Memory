# EVAL DEFINITION: successor-three-arm-harness-v2

## Capability evals

1. Materialize exactly 120 model-task cases for each of `training`, `development`, and
   `sealed_final`, with 20 cases in each general family: paraphrase, same-entity distractor,
   conflicting update, temporal, abstention, and multilingual.
2. Every runtime case has a deterministic 100–1,000-event history and 5–20 updates where the
   family requires state; runtime records contain no expected answer, expected evidence ID, or
   scorer decision.
3. Every temporal case carries a typed `as_of` query. ACE resolves historical evidence through the
   bi-temporal projection; no embedding or natural-language date parsing decides historical truth.
4. Capture uses the same frozen model, tool set, prompt files, token ceiling, latency limit,
   temperature, seed, and arm-ordering rule for no memory, compact rolling summary, and compact ACE.
5. Capture and scoring are separate APIs and commands. The capture module does not read or import
   scorer-oracle files. Sealed-final scoring is allowed only after an explicit capture exists.
6. Blind deterministic scoring detects answer accuracy, correct abstention, evidence accuracy,
   current-state substitution in temporal tasks, pinned loss, poisoning, and tenant leakage without
   receiving the experimental arm as an input.
7. One command reproduces the frozen successor config, runtime descriptor hashes, materialized
   dataset digest, deterministic reference capture, and scored reference result byte for byte.

## Regression evals

1. The original 160-case/480-run Gemini result remains regression-only and unchanged.
2. The 1,500 critical-safety policy evaluation remains zero-failure and separate from model-task
   claims.
3. Context-economics parity remains <= 1.10 against compact rolling summary.
4. The full repository quality, security, build, and clean-wheel reproduction gates pass.

## Success metrics

- Dataset/config/harness capability: 7/7 deterministic checks.
- Reference reproduction: pass^3 = 1.00.
- Frozen controls: zero drift.
- Oracle isolation: zero expected/scorer fields in runtime payloads and no scorer-oracle access in
  capture code.
- This phase creates a valid harness only; it does not authorize a live canary or claim model
  superiority.
