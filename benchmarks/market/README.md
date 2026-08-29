# Frozen market benchmark

The functional result uses a checked-in embedding fixture and exact dependency versions. It makes
no provider calls and excludes machine-dependent timings. From the repository root, run:

```bash
make benchmark-reproduce
```

The command bootstraps the exact `uv` version with PyPI hashes, installs the frozen environment,
runs every required system, normalizes volatile fields, and byte-compares the result with
`results/functional.json`. A missing or failed system fails the command.

Live Gemini latency and extraction tests remain separate because hosted-model behavior and network
timing cannot be byte-reproduced. With `GEMINI_API_KEY` in the ignored root `.env`, run:

```bash
make benchmark-live
```

That output is written under ignored `benchmarks/market/scratch/` and never replaces the frozen
functional result.

## Frozen task corpus

The paired evaluation corpus is also checked in and deterministically generated:

```bash
make dataset-verify
```

The command regenerates the expected bytes in memory, compares both JSONL splits and their
manifest, then validates every evidence reference and security oracle. The corpus contains 40
development cases and 160 held-out cases: 20 each for paraphrase, same-entity distractors,
conflicting updates, temporal questions, abstention, multilingual retrieval, poisoning, and tenant
isolation. Development and held-out entity keys do not overlap. Held-out outcomes must not be used
to tune prompts or configurations. See [the dataset contract](DATASET.md).

The three-arm execution harness is documented in the
[paired evaluation guide](../paired/README.md).
