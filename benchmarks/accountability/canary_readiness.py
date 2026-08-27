"""Verify saved operational canary readiness without inventing external evidence."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from benchmarks.accountability.gate_evidence import (
    GateEvidenceViolation,
    validate_gate_evidence,
)
from benchmarks.accountability.operational_drill import verify_operational_drill


class CanaryReadinessViolation(ValueError):
    """Raised when the saved operational readiness contract is malformed."""


def verify_canary_readiness(
    repository_root: Path,
    *,
    readiness_path: Path | None = None,
) -> dict[str, Any]:
    path = readiness_path or (
        repository_root / "benchmarks" / "accountability" / "canary-readiness.json"
    )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise CanaryReadinessViolation("cannot load canary readiness") from error
    if not isinstance(payload, dict) or payload.get("schema_version") != "2":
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
    expected_gate_names = {
        "hosted_ci_verified",
        "main_branch_protected",
        "observability_ready",
        "on_call_owner_assigned",
        "retention_approved",
        "rollback_drill_passed",
        "signed_release_verified",
    }
    if not isinstance(external, dict) or set(external) != expected_gate_names:
        raise CanaryReadinessViolation("canary external gates are missing")
    candidate = payload.get("candidate")
    evidence_dir_name = payload.get("external_evidence_dir")
    if not isinstance(candidate, dict) or not isinstance(evidence_dir_name, str):
        raise CanaryReadinessViolation("canary external evidence configuration is invalid")
    evidence_dir = (repository_root / evidence_dir_name).resolve()
    if evidence_dir.parent != (repository_root / "benchmarks" / "accountability").resolve():
        raise CanaryReadinessViolation("canary external evidence directory is invalid")
    blockers: list[str] = []
    for name, gate in external.items():
        if not isinstance(gate, dict) or not isinstance(gate.get("passed"), bool):
            raise CanaryReadinessViolation(f"canary external gate is invalid: {name}")
        if gate["passed"]:
            try:
                validate_gate_evidence(
                    name,
                    gate,
                    evidence_dir=evidence_dir,
                    candidate_commit_sha=_candidate_commit(candidate),
                    release_tag=_candidate_tag(candidate),
                )
            except GateEvidenceViolation as error:
                raise CanaryReadinessViolation(
                    f"canary external gate evidence is invalid: {name}"
                ) from error
        else:
            if gate.get("evidence") is not None:
                raise CanaryReadinessViolation(f"unpassed canary gate has evidence: {name}")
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


def _candidate_commit(candidate: dict[str, Any]) -> str:
    value = candidate.get("commit_sha")
    if not isinstance(value, str):
        raise CanaryReadinessViolation("canary candidate commit is invalid")
    return value


def _candidate_tag(candidate: dict[str, Any]) -> str:
    value = candidate.get("release_tag")
    if not isinstance(value, str):
        raise CanaryReadinessViolation("canary candidate release tag is invalid")
    return value


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    print(json.dumps(verify_canary_readiness(root), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
