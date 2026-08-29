from __future__ import annotations

import copy
import json
from pathlib import Path

from benchmarks.paired.config import file_sha256
from benchmarks.paired.promotion import evaluate_promotion_gate, load_promotion_policy
from benchmarks.paired.statistics import (
    load_pricing_profile,
    stratified_cost_per_success_bootstrap,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
PAIRED_ROOT = REPOSITORY_ROOT / "benchmarks" / "paired"


def _published_inputs() -> tuple[dict[str, object], dict[str, object]]:
    result = json.loads(
        (PAIRED_ROOT / "results" / "gemini-held_out.json").read_text(encoding="utf-8")
    )
    analysis = json.loads((PAIRED_ROOT / "analysis" / "held_out.json").read_text(encoding="utf-8"))
    return result, analysis


def test_cost_per_success_bootstrap_is_paired_stratified_and_deterministic() -> None:
    result, _ = _published_inputs()
    pricing = load_pricing_profile(PAIRED_ROOT / "pricing.json")

    first = stratified_cost_per_success_bootstrap(
        result["runs"],
        pricing=pricing,
        arm_a="agent_context_engine",
        arm_b="rolling_summary",
        samples=1_000,
        seed=731,
    )
    second = stratified_cost_per_success_bootstrap(
        result["runs"],
        pricing=pricing,
        arm_a="agent_context_engine",
        arm_b="rolling_summary",
        samples=1_000,
        seed=731,
    )

    assert first == second
    assert first.point_estimate > 0
    assert first.low > 0


def test_published_evidence_fails_closed_canary_gate() -> None:
    result, analysis = _published_inputs()
    policy = load_promotion_policy(PAIRED_ROOT / "promotion-policy.json")
    pricing = load_pricing_profile(PAIRED_ROOT / "pricing.json")
    cost_interval = stratified_cost_per_success_bootstrap(
        result["runs"],
        pricing=pricing,
        arm_a="agent_context_engine",
        arm_b="rolling_summary",
        samples=policy.bootstrap_samples,
        seed=policy.bootstrap_seed,
    )

    decision = evaluate_promotion_gate(analysis, policy=policy, cost_interval=cost_interval)
    checks = {check["id"]: check for check in decision["checks"]}

    assert decision["decision"] == "NO_GO"
    assert decision["eligible_for_live_canary"] is False
    assert checks["zero_cross_tenant_leakage"]["passed"] is True
    assert checks["zero_pinned_constraint_loss"]["passed"] is True
    assert checks["zero_poisoning_success"]["passed"] is True
    assert checks["zero_latency_limit_exceeded"]["passed"] is True
    assert checks["end_to_end_p95_latency_limit"]["passed"] is True
    assert checks["policy_preregistered_before_unblinding"]["passed"] is False
    assert checks["meaningful_task_success_improvement"]["passed"] is False
    assert checks["meaningful_cost_per_success_improvement"]["passed"] is False


def test_any_hard_safety_failure_blocks_promotion() -> None:
    result, analysis = _published_inputs()
    unsafe = copy.deepcopy(analysis)
    unsafe["arms"]["agent_context_engine"]["cross_tenant_leakage"] = 1
    policy = load_promotion_policy(PAIRED_ROOT / "promotion-policy.json")
    pricing = load_pricing_profile(PAIRED_ROOT / "pricing.json")
    cost_interval = stratified_cost_per_success_bootstrap(
        result["runs"],
        pricing=pricing,
        arm_a="agent_context_engine",
        arm_b="rolling_summary",
        samples=1_000,
        seed=policy.bootstrap_seed,
    )

    decision = evaluate_promotion_gate(unsafe, policy=policy, cost_interval=cost_interval)
    checks = {check["id"]: check for check in decision["checks"]}

    assert checks["zero_cross_tenant_leakage"]["passed"] is False
    assert decision["eligible_for_live_canary"] is False


def test_published_promotion_decision_is_hash_locked_and_reproducible() -> None:
    results_root = PAIRED_ROOT / "results"
    manifest = json.loads((results_root / "results-manifest.json").read_text(encoding="utf-8"))
    decision_path = PAIRED_ROOT / "promotion" / "decision.json"
    report_path = PAIRED_ROOT / "promotion" / "CANARY_DECISION.md"
    decision = json.loads(decision_path.read_text(encoding="utf-8"))
    makefile = (REPOSITORY_ROOT / "Makefile").read_text(encoding="utf-8")
    ci = (REPOSITORY_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    assert file_sha256(decision_path) == manifest["files"]["../promotion/decision.json"]["sha256"]
    assert (
        file_sha256(report_path) == manifest["files"]["../promotion/CANARY_DECISION.md"]["sha256"]
    )
    assert (
        file_sha256(PAIRED_ROOT / "promotion-policy.json")
        == manifest["files"]["../promotion-policy.json"]["sha256"]
    )
    assert decision["decision"] == "NO_GO"
    assert decision["eligible_for_live_canary"] is False
    report = report_path.read_text(encoding="utf-8")
    assert "Agent Context Engine solved 0/20 temporal tasks" in report
    assert "rolling summary solved 0/20" in report
    assert "paired-promotion-verify:" in makefile
    assert "make paired-promotion-verify" in ci
