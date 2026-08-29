from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from benchmarks.accountability.reconciliation import (
    ReconciliationViolation,
    build_reconciliation,
    render_reconciliation_report,
    verify_reconciliation,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_reconciliation_explains_why_the_two_results_cannot_be_pooled() -> None:
    result = build_reconciliation(REPOSITORY_ROOT)

    assert result["decision"] == "NO_GO"
    assert result["classification"] == "cross_corpus_reconciliation_non_pooled"
    assert result["shared_controls"] == {
        "model": True,
        "task_prompt_sha256": True,
        "toolset_id": True,
        "config_sha256": False,
        "system_prompt_sha256": False,
    }
    assert set(result["blocking_gates"]) == {
        "cross_configuration_replay_missing",
        "effect_heterogeneity_unresolved",
        "third_independent_corpus_missing",
    }
    assert result["corpora"]["regression"]["cases"] == 160
    assert result["corpora"]["successor"]["cases"] == 120
    assert result["corpora"]["regression"]["ace_vs_rolling_success_gain"] == 0.00625
    assert result["corpora"]["successor"]["ace_vs_rolling_success_gain"] == 0.333333
    assert result["heterogeneity"]["maximum_shared_family_gain_difference"] == 1.0
    assert result["heterogeneity"]["regression_only_families"] == [
        "poisoning",
        "tenant_isolation",
    ]
    assert result["heterogeneity"]["successor_only_families"] == []


def test_reconciliation_preserves_family_level_direction_changes() -> None:
    result = build_reconciliation(REPOSITORY_ROOT)
    families = result["heterogeneity"]["shared_families"]

    assert families["temporal"] == {
        "regression_ace_vs_rolling_gain": 0.0,
        "successor_ace_vs_rolling_gain": 1.0,
        "gain_difference": 1.0,
    }
    assert families["same_entity_distractor"] == {
        "regression_ace_vs_rolling_gain": 0.0,
        "successor_ace_vs_rolling_gain": 1.0,
        "gain_difference": 1.0,
    }
    assert families["multilingual"]["regression_ace_vs_rolling_gain"] == 0.05
    assert families["multilingual"]["successor_ace_vs_rolling_gain"] == 0.0


def test_reconciliation_report_states_the_evidence_boundary() -> None:
    report = render_reconciliation_report(build_reconciliation(REPOSITORY_ROOT))

    assert "**Leadership evidence decision: NO GO.**" in report
    assert "must not be pooled" in report
    assert "160" in report
    assert "120" in report
    assert "Temporal" in report
    assert "Same-entity distractor" in report
    assert "third independently authored corpus" in report


def test_saved_reconciliation_is_byte_reproducible() -> None:
    assert verify_reconciliation(REPOSITORY_ROOT) == {
        "decision": "NO_GO",
        "status": "verified",
    }


def test_reconciliation_verifier_rejects_saved_artifact_drift(tmp_path: Path) -> None:
    repository = tmp_path / "repository"
    for relative in (
        "benchmarks/paired/analysis/held_out.json",
        "benchmarks/successor/analysis/sealed.json",
        "benchmarks/accountability/reconciliation-policy.json",
        "benchmarks/accountability/reconciliation/decision.json",
        "benchmarks/accountability/reconciliation/EVIDENCE_RECONCILIATION_REPORT.md",
    ):
        source = REPOSITORY_ROOT / relative
        target = repository / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    decision_path = repository / "benchmarks/accountability/reconciliation/decision.json"
    changed = json.loads(decision_path.read_text(encoding="utf-8"))
    changed["decision"] = "GO"
    decision_path.write_text(json.dumps(changed), encoding="utf-8")

    with pytest.raises(ReconciliationViolation, match="saved reconciliation differs"):
        verify_reconciliation(repository)


def test_reconciliation_is_part_of_external_reproduction() -> None:
    makefile = (REPOSITORY_ROOT / "Makefile").read_text(encoding="utf-8")

    assert "evidence-reconciliation-verify:" in makefile
    assert "$(MAKE) evidence-reconciliation-verify" in makefile
