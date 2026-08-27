# Eval: evidence reconciliation

## User journey

As a release reviewer, I need contradictory benchmark outcomes reconciled without pooling them so
that canary and leadership decisions use the correct evidence boundary.

## Capability evals

- [x] Reproduce both preserved aggregate outcomes from their hash-bound analysis artifacts.
- [x] Compare model, tool, prompt, and configuration controls explicitly.
- [x] Report family-level ACE-minus-rolling effects for every shared family.
- [x] Identify families present in only one corpus.
- [x] Fail closed when cross-configuration replay and an independent third corpus are absent.
- [x] Generate byte-reproducible JSON and Markdown with one command.

## Regression evals

- [x] Existing 496-test suite passes with one documented skip.
- [x] Overall package coverage remains above 80% (86.79%).
- [x] Ruff check and format validation pass for the new evaluator and tests.
- [x] Saved-artifact drift is rejected.

## Result

Capability: 6/6 passed at pass@1 after implementation. Regression: 496 passed, one documented skip.
Leadership evidence remains `NO_GO` because the two configurations have 100-point family-effect
differences on temporal and same-entity-distractor tasks, and the required cross-replay and third
independent corpus do not exist.
