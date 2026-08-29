# Canary operational reference drill

**Reference drill: PASS. Deployment gate: NOT SATISFIED.**

Two controller instances used a shared SQLite file. A hard invariant activated the first-writer-wins switch, the second instance rejected subsequent canary admission, and the caller could return the request to its baseline path. Telemetry failure also stopped canary admission.

| Check | Result |
|---|---:|
| allowlist rejection | PASS |
| hard invariant activates switch | PASS |
| other instance observes switch | PASS |
| post stop admission returns to baseline | PASS |
| redacted telemetry emitted | PASS |
| durable redacted schema emitted | PASS |
| telemetry failure stops canary | PASS |

This verifies the package contract and multi-instance behavior on one filesystem. It does not prove multi-host propagation, managed-service availability, dashboards, alert delivery, an on-call response, or production rollback timing. Those deployment gates remain fail-closed.
