from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from benchmarks.accountability.operational_drill import (
    OperationalDrillViolation,
    render_operational_drill_report,
    run_operational_drill,
    verify_operational_drill,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_operational_drill_proves_reference_propagation_and_rollback(tmp_path: Path) -> None:
    result = run_operational_drill(tmp_path)

    assert result["classification"] == "single_filesystem_multi_instance_reference"
    assert result["deployment_wide_proof"] is False
    assert result["passed"] is True
    assert result["checks"] == {
        "allowlist_rejection": True,
        "hard_invariant_activates_switch": True,
        "other_instance_observes_switch": True,
        "post_stop_admission_returns_to_baseline": True,
        "redacted_telemetry_emitted": True,
        "durable_redacted_schema_emitted": True,
        "telemetry_failure_stops_canary": True,
    }
    assert result["kill_reason"] == "HARD_INVARIANT_FAILURE"


def test_operational_drill_report_preserves_the_deployment_boundary(tmp_path: Path) -> None:
    report = render_operational_drill_report(run_operational_drill(tmp_path))

    assert "**Reference drill: PASS. Deployment gate: NOT SATISFIED.**" in report
    assert "shared SQLite file" in report
    assert "does not prove multi-host propagation" in report


def test_saved_operational_drill_is_byte_reproducible() -> None:
    assert verify_operational_drill(REPOSITORY_ROOT) == {
        "deployment_wide_proof": False,
        "status": "verified",
    }


def test_operational_drill_verifier_rejects_drift(tmp_path: Path) -> None:
    repository = tmp_path / "repository"
    relative = "benchmarks/accountability/operations/operational-drill.json"
    target = repository / relative
    target.parent.mkdir(parents=True)
    shutil.copyfile(REPOSITORY_ROOT / relative, target)
    report_relative = "benchmarks/accountability/operations/OPERATIONAL_DRILL_REPORT.md"
    report_target = repository / report_relative
    shutil.copyfile(REPOSITORY_ROOT / report_relative, report_target)
    changed = json.loads(target.read_text(encoding="utf-8"))
    changed["deployment_wide_proof"] = True
    target.write_text(json.dumps(changed), encoding="utf-8")

    with pytest.raises(OperationalDrillViolation, match="saved operational drill differs"):
        verify_operational_drill(repository)


def test_operational_drill_is_in_ci_and_external_reproduction() -> None:
    makefile = (REPOSITORY_ROOT / "Makefile").read_text(encoding="utf-8")
    workflow = (REPOSITORY_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    assert "operational-drill-verify:" in makefile
    assert "$(MAKE) operational-drill-verify" in makefile
    assert "make operational-drill-verify" in workflow
