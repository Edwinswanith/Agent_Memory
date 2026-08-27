# Evaluation accountability

This directory separates published regression evidence from the next promotion evaluation.

- `regression-manifest.json` hash-locks the existing 160 held-out cases and their published
  result, analysis, policy, and decision. Those artifacts may catch regressions but may not be
  used to qualify a new release.
- `evaluation-contract.json` freezes the three paired arms, shared controls, router intents,
  split roles, and scorer-only access to sealed-final oracles.
- `promotion-policy-v2.json` pre-registers success, cost, latency, temporal, abstention, and
  zero-tolerance safety gates before the next sealed-final outcomes are opened.
- `hardening/` contains reproducible procedural cases with 100--1,000-event histories and
  5--20 updates. Runtime cases and scorer-only oracles are separate files; the sealed-final
  outcomes are forbidden for tuning. Each zero-tolerance safety family contains 300 cases.
- `hardening/policy-results.json` is the byte-reproducible execution of all 1,500 critical
  cases through the trusted evidence and action policy. It records aggregate zero-tolerance
  failures and a digest of every per-case outcome without exposing outcomes to the runtime.
- `final/` contains the reproduced machine decision and concise final evidence report. The
  provider smoke is connectivity-only; it cannot satisfy statistical promotion gates.
- `../successor/` contains the frozen compact three-arm successor harness. Runtime capture and
  scorer-only oracles are separate, each split contains 120 general tasks with 100--1,000-event
  histories, and the checked-in reference is deterministic harness evidence rather than a live
  performance claim. Its development capture contains 360 real Gemini calls and is scored only
  after capture; development outcomes may guide fixes but cannot authorize a canary.

Run `make accountability-contract-verify hardening-dataset-verify hardening-policy-verify
successor-reproduce` before changing the engine or evaluation harness.
