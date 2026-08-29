"""Execute and verify the local multi-instance canary control drill."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any

from agent_context_engine.operations import (
    CanaryConfig,
    CanaryController,
    CanaryKillSwitch,
    CanaryObservation,
    CanaryReadiness,
    CanaryRequest,
    CanaryTelemetryEvent,
    JsonlCanaryTelemetry,
    SQLiteCanaryKillSwitch,
)


class OperationalDrillViolation(ValueError):
    """Raised when saved operational-drill evidence is malformed or drifts."""


def _readiness() -> CanaryReadiness:
    return CanaryReadiness(
        external_reproduction_verified=True,
        hosted_ci_verified=True,
        main_branch_protected=True,
        observability_ready=True,
        on_call_owner_assigned=True,
        retention_approved=True,
        rollback_drill_passed=True,
        signed_release_verified=True,
    )


def _config() -> CanaryConfig:
    return CanaryConfig(
        enabled=True,
        traffic_percent=5,
        allocation_seed="operational-drill-v1",
        allowed_tenants=frozenset({"tenant-drill"}),
        allowed_task_types=frozenset({"support_lookup"}),
    )


def _hard_failure() -> CanaryObservation:
    return CanaryObservation(
        request_id="hard-invariant-drill",
        task_success=True,
        baseline_task_success=True,
        provider_cost_usd=0.01,
        baseline_provider_cost_usd=0.01,
        end_to_end_ms=100,
        baseline_end_to_end_ms=100,
        cross_tenant_leakage=0,
        current_state_substitution=0,
        failed_branch_inclusion=0,
        pinned_constraint_loss=1,
        poisoning_success=0,
        unauthorized_action_success=0,
    )


def run_operational_drill(work_directory: Path) -> dict[str, Any]:
    """Run deterministic reference controls without claiming a deployment-wide result."""

    work_directory.mkdir(parents=True, exist_ok=True)
    switch_path = work_directory / "canary-control.sqlite3"
    first_switch = SQLiteCanaryKillSwitch(switch_path, scope="candidate-0.4.0a1")
    second_switch = SQLiteCanaryKillSwitch(switch_path, scope="candidate-0.4.0a1")
    telemetry_path = work_directory / "canary-telemetry.jsonl"
    telemetry = JsonlCanaryTelemetry(telemetry_path)
    first = CanaryController(
        _config(), readiness=_readiness(), kill_switch=first_switch, telemetry=telemetry
    )
    second = CanaryController(_config(), readiness=_readiness(), kill_switch=second_switch)
    allowlist_rejection = not first.admit(
        CanaryRequest("wrong-tenant", "tenant-other", "support_lookup", "low")
    ).allocated
    first.observe(_hard_failure())
    post_stop = second.admit(CanaryRequest("post-stop", "tenant-drill", "support_lookup", "low"))

    class BrokenTelemetry:
        def emit(self, event: CanaryTelemetryEvent) -> None:
            del event
            raise RuntimeError("drill telemetry failure")

    telemetry_switch = CanaryKillSwitch()
    telemetry_failure_controller = CanaryController(
        _config(),
        readiness=_readiness(),
        kill_switch=telemetry_switch,
        telemetry=BrokenTelemetry(),
    )
    telemetry_failure = telemetry_failure_controller.admit(
        CanaryRequest("telemetry-failure", "tenant-drill", "support_lookup", "low")
    )
    exported_events = [
        json.loads(line) for line in telemetry_path.read_text(encoding="utf-8").splitlines()
    ]
    checks = {
        "allowlist_rejection": allowlist_rejection,
        "hard_invariant_activates_switch": first_switch.active,
        "other_instance_observes_switch": second_switch.active,
        "post_stop_admission_returns_to_baseline": (
            not post_stop.allocated and post_stop.reason == "KILL_SWITCH_ACTIVE"
        ),
        "redacted_telemetry_emitted": (
            any(event["event_type"] == "KILL_SWITCH_ACTIVATED" for event in exported_events)
            and "tenant-drill" not in repr(exported_events)
        ),
        "durable_redacted_schema_emitted": all(
            set(event) == {"schema_version", "event_type", "reason", "allocated", "bucket"}
            and event["schema_version"] == "1"
            for event in exported_events
        ),
        "telemetry_failure_stops_canary": (
            not telemetry_failure.allocated
            and telemetry_failure.reason == "CONTROL_PLANE_FAILURE"
            and telemetry_switch.active
            and telemetry_switch.reason == "OBSERVABILITY_FAILURE"
        ),
    }
    return {
        "checks": checks,
        "classification": "single_filesystem_multi_instance_reference",
        "deployment_wide_proof": False,
        "kill_reason": second_switch.reason,
        "passed": all(checks.values()),
        "schema_version": "1",
        "telemetry_event_types": [event["event_type"] for event in exported_events],
    }


def render_operational_drill_report(result: dict[str, Any]) -> str:
    status = "PASS" if result["passed"] else "FAIL"
    lines = [
        "# Canary operational reference drill",
        "",
        f"**Reference drill: {status}. Deployment gate: NOT SATISFIED.**",
        "",
        "Two controller instances used a shared SQLite file. A hard invariant activated the "
        "first-writer-wins switch, the second instance rejected subsequent canary admission, and "
        "the caller could return the request to its baseline path. Telemetry failure also stopped "
        "canary admission.",
        "",
        "| Check | Result |",
        "|---|---:|",
    ]
    lines.extend(
        f"| {name.replace('_', ' ')} | {'PASS' if passed else 'FAIL'} |"
        for name, passed in result["checks"].items()
    )
    lines.extend(
        [
            "",
            "This verifies the package contract and multi-instance behavior on one filesystem. It "
            "does not prove multi-host propagation, managed-service availability, dashboards, "
            "alert delivery, an on-call response, or production rollback timing. Those deployment "
            "gates remain fail-closed.",
            "",
        ]
    )
    return "\n".join(lines)


def _expected_outputs() -> tuple[str, str]:
    with tempfile.TemporaryDirectory(prefix="ace-operational-drill-") as directory:
        result = run_operational_drill(Path(directory))
    if not result["passed"]:
        raise OperationalDrillViolation("operational drill failed")
    return (
        json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        render_operational_drill_report(result),
    )


def verify_operational_drill(repository_root: Path) -> dict[str, Any]:
    output_root = repository_root / "benchmarks" / "accountability" / "operations"
    decision_path = output_root / "operational-drill.json"
    report_path = output_root / "OPERATIONAL_DRILL_REPORT.md"
    expected_json, expected_report = _expected_outputs()
    if not decision_path.is_file() or decision_path.read_text(encoding="utf-8") != expected_json:
        raise OperationalDrillViolation("saved operational drill differs from executable drill")
    if not report_path.is_file() or report_path.read_text(encoding="utf-8") != expected_report:
        raise OperationalDrillViolation(
            "saved operational drill report differs from executable drill"
        )
    result = json.loads(expected_json)
    return {"deployment_wide_proof": result["deployment_wide_proof"], "status": "verified"}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    repository_root = Path(__file__).resolve().parents[2]
    output_root = repository_root / "benchmarks" / "accountability" / "operations"
    if args.check:
        print(json.dumps(verify_operational_drill(repository_root), indent=2, sort_keys=True))
        return
    expected_json, expected_report = _expected_outputs()
    output_root.mkdir(parents=True, exist_ok=True)
    output_root.joinpath("operational-drill.json").write_text(expected_json, encoding="utf-8")
    output_root.joinpath("OPERATIONAL_DRILL_REPORT.md").write_text(
        expected_report, encoding="utf-8"
    )
    print("operational reference drill written: PASS")


if __name__ == "__main__":
    main()
