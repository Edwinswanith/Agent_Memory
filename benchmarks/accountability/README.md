# Evaluation accountability

This directory separates published regression evidence from the next promotion evaluation.

- `regression-manifest.json` hash-locks the existing 160 held-out cases and their published
  result, analysis, policy, and decision. Those artifacts may catch regressions but may not be
  used to qualify a new release.
- `evaluation-contract.json` freezes the three paired arms, shared controls, router intents,
  split roles, and scorer-only access to sealed-final oracles.
- `promotion-policy-v2.json` pre-registers success, cost, latency, temporal, abstention, and
  zero-tolerance safety gates before the next sealed-final outcomes are opened.
- `reconciliation-policy.json` and `reconciliation/` compare the earlier 160-task regression with
  the 120-task successor result without pooling heterogeneous configurations. The machine gate is
  `NO_GO` for leadership evidence until cross-configuration replay, effect consistency, and a third
  independently authored corpus are present.
- `operations/` is an executable reference drill for allowlist rejection, hard-invariant stop,
  shared-SQLite propagation, baseline fallback, redacted telemetry, and telemetry-failure stop. It
  passes locally but explicitly does not satisfy the production multi-host deployment gate. The
  optional PostgreSQL backend is exercised by CI against PostgreSQL 16.
- `hardening/` contains reproducible procedural cases with 100--1,000-event histories and
  5--20 updates. Runtime cases and scorer-only oracles are separate files; the sealed-final
  outcomes are forbidden for tuning. Each zero-tolerance safety family contains 300 cases.
- `hardening/policy-results.json` is the byte-reproducible execution of all 1,500 critical
  cases through the trusted evidence and action policy. It records aggregate zero-tolerance
  failures and a digest of every per-case outcome without exposing outcomes to the runtime.
- `final/` contains the reproduced machine decision and concise final evidence report. The
  provider smoke is connectivity-only; it cannot satisfy statistical promotion gates. The sealed
  successor value gate passes, but the final decision stays fail-closed until an independent
  engineer supplies a valid reproduction attestation.
- `../successor/` contains the frozen compact three-arm successor harness. Runtime capture and
  scorer-only oracles are separate, each split contains 120 general tasks with 100--1,000-event
  histories, and the checked-in reference is deterministic harness evidence rather than a live
  performance claim. Its development and sealed-final captures each contain 360 real Gemini calls.
  The sealed capture was hash-published before scorer access, then deterministically rescored and
  evaluated against the preregistered policy. The evidence decision is `GO`; it does not itself
  authorize a live canary.

Run `make accountability-contract-verify hardening-dataset-verify hardening-policy-verify
successor-reproduce successor-sealed-verify evidence-reconciliation-verify
operational-drill-verify final-evidence-verify` before changing the engine or evaluation harness.
