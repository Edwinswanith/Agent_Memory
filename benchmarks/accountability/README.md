# Evaluation accountability

This directory separates published regression evidence from the next promotion evaluation.

- `regression-manifest.json` hash-locks the existing 160 held-out cases and their published
  result, analysis, policy, and decision. Those artifacts may catch regressions but may not be
  used to qualify a new release.
- `evaluation-contract.json` freezes the three paired arms, shared controls, router intents,
  split roles, and scorer-only access to sealed-final oracles.
- `promotion-policy-v2.json` pre-registers success, cost, latency, temporal, abstention, and
  zero-tolerance safety gates before the next sealed-final outcomes are opened.

Run `make accountability-contract-verify` before changing the engine or evaluation harness.
