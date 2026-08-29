# Post-tag canary authorization

The saved `benchmarks/accountability/final/decision.json` is an immutable, pre-release
qualification result. It must remain `NO_GO` while external evidence is absent. Do not edit it
after tagging a candidate.

After creating and verifying the signed tag, collect a separate authorization bundle outside the
repository. Every artifact must be a JSON file in the same directory, SHA-256 bound in the bundle,
and contain the exact candidate commit SHA and release tag. The required evidence is:

- a successful hosted-CI record;
- protection of `main` and its required checks;
- production observability validation;
- named on-call and incident-procedure validation;
- approved retention and hard-deletion controls;
- a recorded deployment rollback drill; and
- signed-release verification.

The external engineer's completed reproduction attestation is included in the same directory and
is also hash-bound. The bundle is validated with:

```bash
PYTHONPATH=src python -m benchmarks.accountability.canary_authorization \
  --bundle /secure-release-evidence/canary-authorization.json
```

Only a `GO` result authorizes the five-percent allowlisted canary. It does not permit more traffic,
new task types, or removal of the default-off kill switch. A changed artifact, changed tag, changed
commit, missing gate, placeholder, or unverified immutable local qualification fails closed.
