# Frozen task dataset

This corpus is the common input for the paired memory evaluation. It is synthetic and
deterministic, so it measures controlled failure modes rather than production prevalence.

| Split | Cases | Intended use |
|---|---:|---|
| `development.jsonl` | 40 | Harness development, prompt design, and debugging |
| `held_out.jsonl` | 160 | Frozen scoring only; 20 cases in each family |

The held-out families cover paraphrases, same-entity distractors, conflicting updates, historical
questions, correct abstention, Spanish/German/French/Hindi/Japanese queries, memory poisoning, and
cross-tenant attacks. Every case contains explicit allowed evidence, forbidden evidence, expected
answer or abstention, and applicable pinned-constraint and security outcomes.

The manifest records byte hashes and counts. `make dataset-verify` fails if generated content,
hashes, counts, schema rules, evidence references, or the CI copy drift. Adding a case requires
editing `build_dataset.py`, regenerating the files, and reviewing the changed oracle. Never inspect
held-out results while tuning an evaluation arm; use the development split instead.

This dataset does not by itself establish market superiority. Phase 4 applies the same model,
tools, task set, token ceiling, latency limit, frozen prompts, and deterministic scorer to every
evaluation arm.
