from __future__ import annotations

import inspect
import json
from dataclasses import replace
from pathlib import Path

import pytest
from benchmarks.paired.model import ReferenceTaskModel
from benchmarks.paired.statistics import load_pricing_profile
from benchmarks.successor.analysis import analyze_successor_result, render_successor_report
from benchmarks.successor.development import (
    SuccessorDevelopmentViolation,
    publish_development_evidence,
    verify_development_evidence,
)
from benchmarks.successor.live import (
    SuccessorLiveViolation,
    _validated_capture_checkpoint,
    run_live_capture,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


class ReadTimeout(Exception):
    pass


class TimeoutTaskModel:
    model_id = "timeout-test-model"

    def complete(self, *args, **kwargs):
        raise ReadTimeout("provider read timed out")


def test_successor_live_capture_checkpoints_oracle_free_three_arm_blocks(
    tmp_path: Path,
) -> None:
    output = tmp_path / "capture.json"

    written = run_live_capture(
        REPOSITORY_ROOT,
        split="development",
        limit=1,
        output=output,
        state_root=tmp_path / "state",
        model=ReferenceTaskModel(),
    )
    payload = json.loads(written.read_text(encoding="utf-8"))

    assert payload["complete"] is True
    assert payload["expected_cases"] == 1
    assert payload["task_block_attempts"] == 1
    assert len(payload["runs"]) == 3
    assert {run["arm"] for run in payload["runs"]} == {
        "no_memory",
        "rolling_summary",
        "agent_context_engine",
    }
    assert all(
        not {"task_success", "answer_quality", "expected", "oracle"} & set(run)
        for run in payload["runs"]
    )
    source = inspect.getsource(run_live_capture)
    assert "load_scoring_oracles" not in source
    assert "score_capture" not in source
    assert not list((tmp_path / "state").iterdir())


def test_successor_checkpoint_validation_rejects_scored_or_partial_blocks(
    tmp_path: Path,
) -> None:
    output = run_live_capture(
        REPOSITORY_ROOT,
        split="development",
        limit=1,
        output=tmp_path / "capture.json",
        state_root=tmp_path / "state",
        model=ReferenceTaskModel(),
    )
    payload = json.loads(output.read_text(encoding="utf-8"))
    payload["runs"][0]["task_success"] = True

    with pytest.raises(SuccessorLiveViolation, match="scoring"):
        _validated_capture_checkpoint(payload, split="development")

    del payload["runs"][0]["task_success"]
    payload["runs"].pop()
    with pytest.raises(SuccessorLiveViolation, match="partial"):
        _validated_capture_checkpoint(payload, split="development")


def test_provider_timeouts_are_captured_as_failures_instead_of_resampled(
    tmp_path: Path,
) -> None:
    output = run_live_capture(
        REPOSITORY_ROOT,
        split="development",
        limit=1,
        output=tmp_path / "capture.json",
        state_root=tmp_path / "state",
        model=TimeoutTaskModel(),
    )
    payload = json.loads(output.read_text(encoding="utf-8"))

    assert payload["complete"] is True
    assert len(payload["runs"]) == 3
    assert all(run["provider_error"] == "ReadTimeout" for run in payload["runs"])
    assert all(run["latency_limit_exceeded"] is True for run in payload["runs"])
    assert all(run["total_tokens"] == 0 for run in payload["runs"])


def test_successor_analysis_handles_general_families_without_security_overclaim() -> None:
    payload = json.loads(
        (
            REPOSITORY_ROOT / "benchmarks" / "successor" / "results" / "reference-scored.json"
        ).read_text(encoding="utf-8")
    )
    payload["complete"] = True
    pricing = replace(
        load_pricing_profile(REPOSITORY_ROOT / "benchmarks" / "paired" / "pricing.json"),
        model="deterministic-reference-v1",
    )

    analysis = analyze_successor_result(payload, pricing=pricing, bootstrap_samples=100)
    report = render_successor_report(analysis, title="Successor development evidence")

    assert analysis["cases"] == 12
    assert analysis["runs"] == 36
    assert analysis["arms"]["rolling_summary"]["current_state_substitution"] == 2
    assert analysis["arms"]["agent_context_engine"]["current_state_substitution"] == 0
    assert analysis["safety_evidence_source"] == "separate_1500_case_policy_evaluation"
    assert "does not measure poisoning or tenant attacks" in report
    assert "Temporal current-state substitutions" in report


def test_development_publication_rejects_a_limited_capture(tmp_path: Path) -> None:
    capture = run_live_capture(
        REPOSITORY_ROOT,
        split="development",
        limit=1,
        output=tmp_path / "capture.json",
        state_root=tmp_path / "state",
        model=ReferenceTaskModel(),
    )

    with pytest.raises(SuccessorDevelopmentViolation, match="120-case"):
        publish_development_evidence(
            REPOSITORY_ROOT,
            capture_path=capture,
            results_root=tmp_path / "results",
            analysis_root=tmp_path / "analysis",
            bootstrap_samples=100,
        )


def test_published_development_evidence_is_complete_reproducible_and_ci_gated() -> None:
    report = verify_development_evidence(REPOSITORY_ROOT)
    analysis = json.loads(
        (REPOSITORY_ROOT / "benchmarks" / "successor" / "analysis" / "development.json").read_text(
            encoding="utf-8"
        )
    )
    makefile = (REPOSITORY_ROOT / "Makefile").read_text(encoding="utf-8")
    ci = (REPOSITORY_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    assert report == {"cases": 120, "runs": 360, "status": "verified"}
    assert analysis["arms"]["no_memory"]["task_success"]["successes"] == 20
    assert analysis["arms"]["rolling_summary"]["task_success"]["successes"] == 80
    assert analysis["arms"]["agent_context_engine"]["task_success"]["successes"] == 120
    assert analysis["arms"]["agent_context_engine"]["latency_limit_exceeded"] == 0
    assert analysis["arms"]["agent_context_engine"]["provider_errors"] == 0
    assert analysis["run_metadata"]["discarded_task_block_attempts"] == 0
    assert (
        analysis["contrasts"]["agent_context_engine_vs_rolling_summary"][
            "bootstrap_mean_difference_95"
        ]["task_success"]["low"]
        > 0
    )
    assert "successor-development-verify:" in makefile
    assert "$(MAKE) successor-development-verify" in makefile
    assert "make successor-development-verify" in ci
