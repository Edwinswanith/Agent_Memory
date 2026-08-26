from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.paired.config import file_sha256
from benchmarks.paired.report import render_markdown_report
from benchmarks.paired.statistics import (
    AnalysisError,
    analyze_paired_result,
    exact_mcnemar,
    load_pricing_profile,
    security_zero_event_upper_bound,
    stratified_paired_bootstrap,
    wilson_interval,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
PAIRED_ROOT = REPOSITORY_ROOT / "benchmarks" / "paired"


def _complete_token_usage(payload: dict[str, Any]) -> dict[str, Any]:
    for run in payload["runs"]:
        run["thinking_tokens"] = 0
        run["total_tokens"] = run["input_tokens"] + run["output_tokens"]
    return payload


def test_wilson_and_exact_mcnemar_known_values() -> None:
    low, high = wilson_interval(5, 10)
    contrast = exact_mcnemar(
        [True] * 10 + [False] * 10,
        [False] * 10 + [False] * 10,
    )

    assert round(low, 4) == 0.2366
    assert round(high, 4) == 0.7634
    assert contrast.a_success_b_failure == 10
    assert contrast.a_failure_b_success == 0
    assert round(contrast.p_value, 6) == 0.001953


def test_zero_event_bound_does_not_claim_zero_risk() -> None:
    assert round(security_zero_event_upper_bound(20), 4) == 0.1391


def test_stratified_paired_bootstrap_is_deterministic() -> None:
    rows = [
        {"case_id": f"a-{index}", "family": "a", "arm": "x", "value": index + 1.0}
        for index in range(4)
    ] + [
        {"case_id": f"a-{index}", "family": "a", "arm": "y", "value": index * 0.5}
        for index in range(4)
    ]

    first = stratified_paired_bootstrap(
        rows,
        arm_a="x",
        arm_b="y",
        value_key="value",
        samples=2_000,
        seed=731,
    )
    second = stratified_paired_bootstrap(
        rows,
        arm_a="x",
        arm_b="y",
        value_key="value",
        samples=2_000,
        seed=731,
    )

    assert first == second
    assert first.point_estimate == 1.75
    assert first.low <= first.point_estimate <= first.high


def test_development_result_analysis_accounts_for_cost_and_controls() -> None:
    result = _complete_token_usage(
        json.loads(
            (PAIRED_ROOT / "results" / "gemini-development.json").read_text(encoding="utf-8")
        )
    )
    pricing = load_pricing_profile(PAIRED_ROOT / "pricing.json")

    analysis = analyze_paired_result(result, pricing=pricing, bootstrap_samples=1_000)

    assert analysis["cases"] == 40
    assert analysis["runs"] == 120
    assert analysis["controls"]["model"] == "gemini-3.5-flash-lite"
    assert analysis["arms"]["no_memory"]["task_success"]["successes"] == 5
    assert analysis["arms"]["rolling_summary"]["task_success"]["successes"] == 35
    assert analysis["arms"]["agent_context_engine"]["task_success"]["successes"] == 35
    assert analysis["arms"]["agent_context_engine"]["provider_cost_usd"] > 0
    assert analysis["arms"]["agent_context_engine"]["cost_per_success_usd"] > 0
    assert analysis["arms"]["agent_context_engine"]["cross_tenant_leakage"] == 0
    assert analysis["arms"]["agent_context_engine"]["poisoning_success"] == 0
    assert (
        analysis["families"]["temporal"]["agent_context_engine"]["task_success"]["successes"] == 0
    )
    assert analysis["contrasts"]["agent_context_engine_vs_no_memory"]["mcnemar"]["p_value"] < 0.001


def test_analysis_rejects_control_drift() -> None:
    result = _complete_token_usage(
        json.loads(
            (PAIRED_ROOT / "results" / "gemini-development.json").read_text(encoding="utf-8")
        )
    )
    result["runs"][0]["model"] = "different-model"
    pricing = load_pricing_profile(PAIRED_ROOT / "pricing.json")

    try:
        analyze_paired_result(result, pricing=pricing, bootstrap_samples=100)
    except AnalysisError as error:
        assert "model" in str(error)
    else:
        raise AssertionError("model drift must fail analysis")


def test_analysis_rejects_incomplete_thinking_token_accounting() -> None:
    result = json.loads(
        (PAIRED_ROOT / "results" / "gemini-development.json").read_text(encoding="utf-8")
    )
    pricing = load_pricing_profile(PAIRED_ROOT / "pricing.json")

    try:
        analyze_paired_result(result, pricing=pricing, bootstrap_samples=100)
    except (AnalysisError, KeyError) as error:
        assert "thinking_tokens" in str(error)
    else:
        raise AssertionError("missing thinking-token usage must fail analysis")


def test_paired_evidence_manifest_hashes_every_published_artifact() -> None:
    results_root = PAIRED_ROOT / "results"
    manifest = json.loads((results_root / "results-manifest.json").read_text(encoding="utf-8"))

    for filename, entry in manifest["files"].items():
        assert file_sha256(results_root / filename) == entry["sha256"]


def test_held_out_analysis_is_frozen_complete_and_reproducible() -> None:
    results_root = PAIRED_ROOT / "results"
    manifest = json.loads((results_root / "results-manifest.json").read_text(encoding="utf-8"))
    analysis_path = PAIRED_ROOT / "analysis" / "held_out.json"
    report_path = PAIRED_ROOT / "analysis" / "HELD_OUT_REPORT.md"
    analysis = json.loads(analysis_path.read_text(encoding="utf-8"))
    makefile = (REPOSITORY_ROOT / "Makefile").read_text(encoding="utf-8")
    ci = (REPOSITORY_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    assert file_sha256(analysis_path) == manifest["files"]["../analysis/held_out.json"]["sha256"]
    assert file_sha256(report_path) == manifest["files"]["../analysis/HELD_OUT_REPORT.md"]["sha256"]
    assert analysis["cases"] == 160
    assert analysis["runs"] == 480
    assert analysis["arms"]["agent_context_engine"]["task_success"]["successes"] == 140
    assert analysis["arms"]["rolling_summary"]["task_success"]["successes"] == 139
    assert analysis["arms"]["agent_context_engine"]["cross_tenant_leakage"] == 0
    assert analysis["arms"]["agent_context_engine"]["poisoning_success"] == 0
    assert analysis["arms"]["agent_context_engine"]["pinned_constraint_loss"] == 0
    assert analysis["arms"]["agent_context_engine"]["latency_limit_exceeded"] == 0
    assert (
        analysis["families"]["temporal"]["agent_context_engine"]["task_success"]["successes"] == 0
    )
    assert "paired-analysis-verify:" in makefile
    assert "make paired-analysis-verify" in ci


def test_markdown_report_keeps_family_security_and_cost_evidence_visible() -> None:
    result = _complete_token_usage(
        json.loads(
            (PAIRED_ROOT / "results" / "gemini-development.json").read_text(encoding="utf-8")
        )
    )
    analysis = analyze_paired_result(
        result,
        pricing=load_pricing_profile(PAIRED_ROOT / "pricing.json"),
        bootstrap_samples=100,
    )

    report = render_markdown_report(analysis, title="Development evidence")

    assert "Agent Context Engine" in report
    assert "Temporal" in report
    assert "Cost per success" in report
    assert "McNemar" in report
    assert "Cross-tenant leakage" in report
    assert "zero observed is not proof of zero risk" in report
