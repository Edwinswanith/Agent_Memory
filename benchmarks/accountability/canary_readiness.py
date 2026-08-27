"""Verify saved operational canary readiness without inventing external evidence."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from benchmarks.accountability.operational_drill import verify_operational_drill


class CanaryReadinessViolation(ValueError):
    """Raised when the saved operational readiness contract is malformed."""


def verify_canary_readiness(repository_root: Path) -> dict[str, Any]:
    path = repository_root / "benchmarks" / "accountability" / "canary-readiness.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise CanaryReadinessViolation("cannot load canary readiness") from error
    if not isinstance(payload, dict) or payload.get("schema_version") != "1":
        raise CanaryReadinessViolation("canary readiness schema is invalid")
    expected_controls = {
        "allowlisted_low_risk_only": True,
        "default_disabled": True,
        "deployment_wide_kill_switch_required": True,
        "deterministic_allocation": True,
        "hard_invariant_auto_stop": True,
        "kill_switch_checked_each_admission": True,
        "maximum_cost_per_success_ratio": 1.1,
        "maximum_p95_latency_ratio": 1.15,
        "maximum_task_success_deficit": 0.03,
        "maximum_traffic_percent": 10,
        "minimum_monitoring_pairs": 20,
        "paired_value_economic_auto_stop": True,
        "persistent_shared_reference_kill_switch": True,
        "redacted_operational_telemetry": True,
        "control_plane_failure_auto_stop": True,
        "deployment_shared_postgres_backend": True,
        "deployment_shared_postgres_memory_backend": True,
    }
    if payload.get("runtime_controls") != expected_controls:
        raise CanaryReadinessViolation("canary runtime controls are incomplete")
    traffic = payload.get("traffic_percent")
    if not isinstance(traffic, int) or isinstance(traffic, bool) or not 5 <= traffic <= 10:
        raise CanaryReadinessViolation("canary traffic must be between 5 and 10 percent")
    external = payload.get("external_gates")
    if not isinstance(external, dict) or not external:
        raise CanaryReadinessViolation("canary external gates are missing")
    blockers: list[str] = []
    for name, gate in external.items():
        if not isinstance(gate, dict) or not isinstance(gate.get("passed"), bool):
            raise CanaryReadinessViolation(f"canary external gate is invalid: {name}")
        if gate["passed"]:
            evidence = gate.get("evidence")
            if not isinstance(evidence, str) or not evidence.strip():
                raise CanaryReadinessViolation(f"passed canary gate lacks evidence: {name}")
        else:
            blockers.append(str(name))
    local_preflight = payload.get("local_preflight")
    if local_preflight != {
        "operational_drill": "benchmarks/accountability/operations/operational-drill.json"
    }:
        raise CanaryReadinessViolation("canary local preflight is incomplete")
    drill = verify_operational_drill(repository_root)
    return {
        "blocking_gates": sorted(blockers),
        "local_preflight_verified": drill["status"] == "verified",
        "runtime_controls_verified": True,
        "traffic_percent": traffic,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    print(json.dumps(verify_canary_readiness(root), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
