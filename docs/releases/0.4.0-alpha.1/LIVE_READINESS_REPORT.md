# Live readiness report

Date: 2026-08-27

## Decision

**NO GO for live traffic.** The sealed evidence qualifies the implementation for a controlled
canary on measured value and deterministic safety, but release, independent-reproduction, and
operational gates are not complete.

## Evidence that passed

- Sealed Gemini run: 120 paired tasks, 360 arm runs, 120 first-pass task-block attempts, no
  discarded or partial blocks, no provider errors, and no latency-limit failures.
- Agent Context Engine task success: 120/120; rolling summary: 80/120; no memory: 20/120.
- ACE versus rolling summary: +33.3 percentage points; paired bootstrap 95% lower bound +33.3
  points; exact McNemar p=1.82e-12.
- ACE/rolling cost per successful task ratio: 0.636; p95 latency ratio: 0.994; ACE used 15.3%
  fewer context tokens.
- ACE abstention and temporal accuracy: 100%; current-state substitutions: zero.
- Separate deterministic safety evaluation: 1,500 critical cases, 300 in each category, 827,871
  materialized history events, and zero observed cross-tenant leakage, current-state substitution,
  failed-branch inclusion, pinned-constraint loss, poisoning success, or unauthorized action.
- Exact-commit local reproduction passed 519 tests with nine documented environment-dependent
  skips, package build/install, locked audits, and every saved benchmark/evidence check. Hosted CI
  must supply PostgreSQL and execute the eight locally skipped integration tests before release.

## Runtime canary controls implemented

- Default off; enabled traffic must be 5–10%.
- Deterministic request allocation with tenant, task-type, and low-risk allowlists.
- Every admission checks the kill-switch backend.
- Any observed hard-invariant failure activates the switch immediately.
- After 20 paired outcomes, the switch activates if task-success deficit exceeds 3 points,
  cost per successful task exceeds 1.10x baseline, or p95 latency exceeds 1.15x baseline.
- The local operational drill passes shared-state propagation, allowlist rejection, baseline
  fallback, redacted telemetry, and telemetry-failure stop checks.

The package now includes process-local, shared-SQLite reference, and optional PostgreSQL kill-switch
backends, redacted telemetry, and fail-closed behavior when either control state or telemetry is
unavailable. The reproducible reference drill proves two instances sharing one filesystem. It does
not prove production multi-host propagation, alert delivery, or rollback timing.

## Current blockers

- An engineer outside the implementation effort has not reproduced and signed the exact candidate.
- The candidate changes are not merged to the GitHub default branch `main`.
- Hosted CI success and required `main` branch protection have not been verified.
- A signed immutable `v0.4.0-alpha.1` tag and GitHub prerelease do not exist.
- Deployment-wide observability, alerts, retention approval, and an on-call owner lack evidence.
- Deployment-wide kill-switch propagation and rollback drills have not passed.

Read-only remote inspection found `main` at `1f174775d1ac2091681e42f4637b005441095fe4` and no
`v0.4.0-alpha.1` tag. GitHub API verification of branch protection and hosted checks was unavailable
because the local `gh` credential returned HTTP 401, so those gates remain unverified.

## Required sequence to authorize a 5% canary

1. Review and merge the candidate through a pull request to protected `main`; require all Python
   3.11, 3.12, and 3.13 CI checks.
2. Have an independent engineer run `make external-reproduce` from a fresh clone of that exact
   commit, complete the template, attach the log hash, and sign the attestation.
3. Verify the signature and evidence hashes, then record the accepted attestation.
4. Deploy the distributed kill switch, dashboards, alerts, owner rota, and retention controls;
   run tenant-isolation, hard-stop, and rollback drills and record their evidence.
5. Create and verify the signed immutable alpha tag, let the release workflow rebuild and attest
   artifacts, and verify the downloaded hashes.
6. Mark readiness gates passed only with evidence, regenerate the final decision, and proceed only
   if it becomes `GO`.
7. Start at 5% for allowlisted low-risk tasks. Any hard-invariant, value, cost, or latency stop must
   immediately return traffic to the existing workflow.

This evidence supports a carefully gated canary after the blockers clear. It does not yet support
general availability or a broad market-leadership claim.
