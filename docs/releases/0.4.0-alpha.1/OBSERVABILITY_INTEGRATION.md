# Canary observability integration

`JsonlCanaryTelemetry` is the package-owned, fail-closed telemetry boundary for a canary host.
It writes one fsynced JSON object per controller event and exports only this schema:

```json
{"allocated": true, "bucket": 42, "event_type": "ADMISSION", "reason": "ALLOCATED", "schema_version": "1"}
```

It never exports tenant identifiers, request identifiers, prompts, memory content, provider payloads,
or raw error text. A write failure propagates to `CanaryController`, which activates the kill switch
and returns the request to the baseline path.

## Host integration

Configure a path on durable storage accessible to the host log collector, then pass the sink to the
controller:

```python
from pathlib import Path
from agent_context_engine.operations import JsonlCanaryTelemetry

telemetry = JsonlCanaryTelemetry(Path("/var/log/agent-context/canary.jsonl"))
```

The deployment must collect this stream and alert immediately on `KILL_SWITCH_ACTIVATED`,
`CONTROL_PLANE_FAILURE`, `HARD_INVARIANT_FAILURE`, and `VALUE_OR_ECONOMIC_REGRESSION`. It must
also dashboard allocation volume, baseline fallback volume, safety-stop count, and the paired
task-success, cost-per-success, and p95-latency controls. Do not infer user, tenant, or memory
content from telemetry labels.

## Acceptance evidence still required

Local tests prove the fixed redacted schema, durable append behavior, and fail-closed telemetry
handling. They do not prove a managed collector, dashboard freshness, alert delivery, retention,
or responder acknowledgement. Keep `observability_ready` false until a deployment owner supplies
hash-bound evidence for those checks in the external canary authorization bundle.
