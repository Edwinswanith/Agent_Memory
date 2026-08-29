# `0.4.0-alpha.1` release checklist

The alpha may package evaluation evidence, but it must state that production use and a live canary
are not authorized. Do not convert the current `NO_GO` promotion decision into a release claim.

## Repository controls

- [ ] Candidate changes are merged to the GitHub default branch `main`
- [ ] `main` protection requires the Python 3.11, 3.12, and 3.13 CI checks and reviewed pull requests
- [ ] The candidate commit has a successful hosted CI run and retained build/validation manifests
- [ ] The release commit and tree are recorded in the release notes

## External reproduction

- [ ] An engineer outside the implementation work follows `INDEPENDENT_REPRODUCTION.md`
- [ ] Reproduction is completed from a fresh clone without maintainer assistance
- [ ] The completed attestation, terminal log, commit SHA, and artifact hashes are reviewed
- [ ] Any environmental difference or warning is disclosed; failures are not waived informally

## Signed immutable release

- [ ] A maintainer signing key is configured and its public identity is published
- [ ] The ASCII-armored public key is stored as GitHub secret `RELEASE_SIGNING_PUBLIC_KEY`
- [ ] Its full primary fingerprint is stored as GitHub variable `RELEASE_SIGNING_FINGERPRINT`
- [ ] Create the signed annotated tag only on the approved `main` commit:

```bash
git tag -s v0.4.0-alpha.1 -m "Agent Context Engine 0.4.0-alpha.1"
git verify-tag v0.4.0-alpha.1
git push origin v0.4.0-alpha.1
```

- [ ] Confirm the release workflow verifies the signature, reruns CI, attests distributions, and
      creates an immutable GitHub prerelease
- [ ] Download the release assets and independently compare their manifest hashes
- [ ] Confirm release notes link the held-out report and `NO_GO` canary decision

## Low-risk canary authorization

- [ ] Keep `benchmarks/accountability/final/decision.json` unchanged after the signed tag; it is
      the immutable pre-release qualification and remains `NO_GO` without external evidence
- [ ] Produce the hash-bound, commit-and-tag-bound external bundle described in
      `CANARY_AUTHORIZATION.md`; do not place free-form approval text in a gate
- [ ] Validate the bundle with `python -m benchmarks.accountability.canary_authorization --bundle …`
- [ ] Prove the deployment-wide kill switch is checked on every admission and propagates instantly
- [x] Pass the local shared-state, fail-closed telemetry, and baseline-fallback reference drill with
      `make operational-drill-verify` (this does not satisfy the deployment-wide item above)
- [ ] Limit deterministic allocation to five percent of allowlisted tenants and low-risk task types
- [ ] Assign an on-call owner and verify dashboards, alerts, retention, and incident procedures
- [ ] Run and record rollback, tenant-isolation, and hard-invariant auto-stop drills
- [ ] Proceed only when the post-tag authorization verifier reports `GO`

Never move or recreate the tag. If any artifact or contract is wrong, increment the prerelease
version and produce a new signed tag.
