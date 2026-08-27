# Independent reproduction

This handoff lets an external engineer reproduce the `0.4.0-alpha.1` build and saved evaluation
evidence without maintainer assistance. It does not rerun the paid Gemini calls: hosted responses
are not byte-deterministic. It verifies the complete raw capture, deterministic rescoring,
statistics, promotion decision, package, and frozen offline market benchmark from a clean checkout.

## Prerequisites

- macOS or Linux with Git, Python 3.11 or newer, and network access for locked dependencies
- A fresh clone at the exact candidate commit, with no copied virtual environments or benchmark data
- No Gemini API key is required

## One-command procedure

```bash
git clone https://github.com/Edwinswanith/Agent_Memory.git
cd Agent_Memory
git checkout --detach <RELEASE_COMMIT_SHA>
set -o pipefail
make external-reproduce 2>&1 | tee external-reproduction.log
```

The command bootstraps checksum-pinned `uv 0.12.5`, installs the frozen Python 3.11.9 environment,
validates release identity, runs lint/types/security/tests, checks 100% critical-ledger coverage,
builds and clean-installs the wheel, audits locked dependencies, and reproduces every frozen dataset,
benchmark, statistical report, sealed evidence manifest, and canary decision. It also verifies
`REPRODUCTION_EXPECTATIONS.json`, which binds the handoff to exact evidence hashes.

Expected evidence:

- 519 tests pass; the documented Python-version warning-policy test and eight PostgreSQL integration
  tests may be skipped when `ACE_TEST_POSTGRES_DSN` is not supplied. Hosted CI must run all eight
  PostgreSQL tests against its PostgreSQL 16 service.
- Held-out dataset SHA-256 is `096aeaf91625ed1f02fda5c5c2ef5b43c5c85c826c36ba19e0020bacf8940433`
- Frozen market result SHA-256 is `af698d052a899000284062d4a2a9904219355c1ae969d3c69961576b398f2686`
- Paired reference contains 40 cases and 120 runs
- Held-out analysis contains 160 cases and 480 runs
- The sealed successor capture contains 120 cases and 360 runs with SHA-256
  `895878449c32061dae80e559c45e05875a033f1266d4c5fe313b7c7d6ca74472`
- The successor evidence decision reproduces as `GO`; the combined decision remains `NO_GO` before
  the independent attestation is accepted
- The cross-corpus leadership reconciliation reproduces as `NO_GO`; contradictory evaluations are
  not pooled
- Both root and frozen-market dependency audits report no known vulnerabilities at reproduction time

After completion, copy `ATTESTATION_TEMPLATE.json`, replace every placeholder, attach the terminal
log, and sign the attestation or its SHA-256 using the engineer's normal verified identity. The
maintainer must verify the signature and evidence-manifest hash before hash-binding the completed
file in the external canary authorization bundle described in `CANARY_AUTHORIZATION.md`. Do not
mark the reproduction complete if the engineer needed unpublished files, maintainer intervention,
or a modified command.

An optional fresh hosted-model replication requires separate billing, a new untouched split, and a
new output directory. It must never overwrite or merge with the published capture.
