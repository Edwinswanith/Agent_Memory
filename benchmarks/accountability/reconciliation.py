"""Reconcile heterogeneous paired evaluations without pooling their outcomes."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


class ReconciliationViolation(ValueError):
    """Raised when reconciliation inputs or saved outputs violate the contract."""


def _load_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReconciliationViolation(f"cannot load reconciliation source {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ReconciliationViolation(f"reconciliation source must be an object: {path}")
    return value


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as artifact:
        for chunk in iter(lambda: artifact.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _metric(mapping: dict[str, Any], *keys: str) -> float:
    value: Any = mapping
    for key in keys:
        if not isinstance(value, dict) or key not in value:
            raise ReconciliationViolation(f"missing reconciliation metric: {'.'.join(keys)}")
        value = value[key]
    if not isinstance(value, int | float) or isinstance(value, bool):
        raise ReconciliationViolation(f"non-numeric reconciliation metric: {'.'.join(keys)}")
    return float(value)


def _validate_analysis(value: dict[str, Any], *, expected_split: str) -> None:
    if value.get("schema_version") != "1" or value.get("split") != expected_split:
        raise ReconciliationViolation(f"invalid {expected_split} analysis identity")
    cases = value.get("cases")
    runs = value.get("runs")
    if not isinstance(cases, int) or isinstance(cases, bool) or cases < 1 or runs != cases * 3:
        raise ReconciliationViolation(f"invalid {expected_split} paired counts")
    controls = value.get("controls")
    families = value.get("families")
    arms = value.get("arms")
    if not all(isinstance(item, dict) for item in (controls, families, arms)):
        raise ReconciliationViolation(f"invalid {expected_split} analysis structure")
    for arm in ("agent_context_engine", "rolling_summary", "no_memory"):
        if arm not in arms:
            raise ReconciliationViolation(f"missing {expected_split} arm: {arm}")


def _corpus_summary(value: dict[str, Any]) -> dict[str, Any]:
    ace = value["arms"]["agent_context_engine"]
    rolling = value["arms"]["rolling_summary"]
    contrast = value["contrasts"]["agent_context_engine_vs_rolling_summary"]
    ace_cost = _metric(ace, "cost_per_success_usd")
    rolling_cost = _metric(rolling, "cost_per_success_usd")
    return {
        "ace_context_tokens_mean": _metric(ace, "context_tokens", "mean"),
        "ace_task_success": _metric(ace, "task_success", "rate"),
        "ace_vs_rolling_cost_per_success_ratio": round(ace_cost / rolling_cost, 6),
        "ace_vs_rolling_success_gain": _metric(contrast, "task_success_rate_difference"),
        "cases": int(value["cases"]),
        "controls": dict(value["controls"]),
        "families": sorted(value["families"]),
        "rolling_context_tokens_mean": _metric(rolling, "context_tokens", "mean"),
        "rolling_task_success": _metric(rolling, "task_success", "rate"),
        "split": value["split"],
    }


def _family_gain(value: dict[str, Any], family: str) -> float:
    family_result = value["families"][family]
    ace = _metric(family_result, "agent_context_engine", "task_success", "rate")
    rolling = _metric(family_result, "rolling_summary", "task_success", "rate")
    return round(ace - rolling, 6)


def build_reconciliation(repository_root: Path) -> dict[str, Any]:
    """Build a fail-closed explanation of the preserved regression and successor results."""

    accountability = repository_root / "benchmarks" / "accountability"
    regression_path = repository_root / "benchmarks" / "paired" / "analysis" / "held_out.json"
    successor_path = repository_root / "benchmarks" / "successor" / "analysis" / "sealed.json"
    policy_path = accountability / "reconciliation-policy.json"
    regression = _load_object(regression_path)
    successor = _load_object(successor_path)
    policy = _load_object(policy_path)
    _validate_analysis(regression, expected_split="held_out")
    _validate_analysis(successor, expected_split="sealed_final")
    if policy.get("schema_version") != "1":
        raise ReconciliationViolation("invalid reconciliation policy")

    control_names = (
        "model",
        "task_prompt_sha256",
        "toolset_id",
        "config_sha256",
        "system_prompt_sha256",
    )
    shared_controls = {
        name: regression["controls"].get(name) == successor["controls"].get(name)
        for name in control_names
    }
    regression_families = set(regression["families"])
    successor_families = set(successor["families"])
    shared_families: dict[str, dict[str, float]] = {}
    maximum_difference = 0.0
    for family in sorted(regression_families & successor_families):
        regression_gain = _family_gain(regression, family)
        successor_gain = _family_gain(successor, family)
        gain_difference = round(abs(successor_gain - regression_gain), 6)
        maximum_difference = max(maximum_difference, gain_difference)
        shared_families[family] = {
            "regression_ace_vs_rolling_gain": regression_gain,
            "successor_ace_vs_rolling_gain": successor_gain,
            "gain_difference": gain_difference,
        }

    threshold = policy.get("maximum_shared_family_gain_difference")
    if not isinstance(threshold, int | float) or isinstance(threshold, bool) or threshold < 0:
        raise ReconciliationViolation("invalid heterogeneity threshold")
    blockers = ["cross_configuration_replay_missing", "third_independent_corpus_missing"]
    if maximum_difference > float(threshold):
        blockers.append("effect_heterogeneity_unresolved")
    return {
        "blocking_gates": sorted(blockers),
        "classification": "cross_corpus_reconciliation_non_pooled",
        "corpora": {
            "regression": _corpus_summary(regression),
            "successor": _corpus_summary(successor),
        },
        "decision": "NO_GO" if blockers else "GO",
        "heterogeneity": {
            "maximum_allowed_shared_family_gain_difference": float(threshold),
            "maximum_shared_family_gain_difference": round(maximum_difference, 6),
            "regression_only_families": sorted(regression_families - successor_families),
            "shared_families": shared_families,
            "successor_only_families": sorted(successor_families - regression_families),
        },
        "required_next_evaluation": {
            "cross_configuration_replay": True,
            "independently_authored_untouched_corpus": True,
            "same_model_tools_limits_and_scorer": True,
            "minimum_independent_corpora": int(policy["minimum_independent_corpora"]),
        },
        "schema_version": "1",
        "shared_controls": shared_controls,
        "source_sha256": {
            "policy": _sha256(policy_path),
            "regression_analysis": _sha256(regression_path),
            "successor_analysis": _sha256(successor_path),
        },
    }


def _percent(value: float) -> str:
    return f"{value * 100:.1f}%"


def _family_label(value: str) -> str:
    label = value.replace("_", " ").capitalize()
    return label.replace("Same entity", "Same-entity")


def render_reconciliation_report(result: dict[str, Any]) -> str:
    """Render the cross-corpus evidence boundary and the next required experiment."""

    regression = result["corpora"]["regression"]
    successor = result["corpora"]["successor"]
    lines = [
        "# Cross-corpus evidence reconciliation",
        "",
        f"**Leadership evidence decision: {result['decision'].replace('_', ' ')}.** The two "
        "preserved evaluations must not be pooled or presented as one market-performance result.",
        "",
        "| Corpus | Cases | ACE success | Rolling success | ACE minus rolling | "
        "ACE/rolling cost per success |",
        "|---|---:|---:|---:|---:|---:|",
        f"| Regression held-out | {regression['cases']} | "
        f"{_percent(regression['ace_task_success'])} | "
        f"{_percent(regression['rolling_task_success'])} | "
        f"{_percent(regression['ace_vs_rolling_success_gain'])} | "
        f"{regression['ace_vs_rolling_cost_per_success_ratio']:.3f}x |",
        f"| Successor sealed-final | {successor['cases']} | "
        f"{_percent(successor['ace_task_success'])} | "
        f"{_percent(successor['rolling_task_success'])} | "
        f"{_percent(successor['ace_vs_rolling_success_gain'])} | "
        f"{successor['ace_vs_rolling_cost_per_success_ratio']:.3f}x |",
        "",
        "The model, toolset, and task prompt match. The frozen configuration and system prompt "
        "do not match, and the task-family coverage differs.",
        "",
        "## Shared-family effect differences",
        "",
        "| Family | Regression gain | Successor gain | Absolute difference |",
        "|---|---:|---:|---:|",
    ]
    for family, values in result["heterogeneity"]["shared_families"].items():
        lines.append(
            f"| {_family_label(family)} | "
            f"{_percent(values['regression_ace_vs_rolling_gain'])} | "
            f"{_percent(values['successor_ace_vs_rolling_gain'])} | "
            f"{_percent(values['gain_difference'])} |"
        )
    lines.extend(
        [
            "",
            "Temporal and same-entity distractor behavior changes direction materially between "
            "the two configurations. The earlier corpus also contains poisoning and "
            "tenant-isolation families that are absent from the successor general suite.",
            "",
            "## Required next evidence",
            "",
            "1. Replay both frozen configurations on both compatible corpora using one scorer.",
            "2. Run a third independently authored corpus that neither configuration has seen.",
            "3. Hold model, tools, limits, scoring, pricing, and operational accounting constant.",
            "4. Report family-level effects and retain contradictory results rather than "
            "averaging them away.",
            "",
            "Until those gates pass, the successor result supports a bounded canary decision only; "
            "it does not support a broad technical- or market-leadership claim.",
            "",
        ]
    )
    return "\n".join(lines)


def verify_reconciliation(repository_root: Path) -> dict[str, str]:
    """Verify the saved machine decision and report byte-for-byte."""

    output_root = repository_root / "benchmarks" / "accountability" / "reconciliation"
    decision_path = output_root / "decision.json"
    report_path = output_root / "EVIDENCE_RECONCILIATION_REPORT.md"
    expected = build_reconciliation(repository_root)
    expected_json = json.dumps(expected, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    expected_report = render_reconciliation_report(expected)
    if not decision_path.is_file() or decision_path.read_text(encoding="utf-8") != expected_json:
        raise ReconciliationViolation("saved reconciliation differs from source evidence")
    if not report_path.is_file() or report_path.read_text(encoding="utf-8") != expected_report:
        raise ReconciliationViolation("saved reconciliation report differs from source evidence")
    return {"decision": str(expected["decision"]), "status": "verified"}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    repository_root = Path(__file__).resolve().parents[2]
    output_root = repository_root / "benchmarks" / "accountability" / "reconciliation"
    if args.check:
        result = verify_reconciliation(repository_root)
        print(f"evidence reconciliation verified: {result['decision']}")
        return
    result = build_reconciliation(repository_root)
    output_root.mkdir(parents=True, exist_ok=True)
    output_root.joinpath("decision.json").write_text(
        json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    output_root.joinpath("EVIDENCE_RECONCILIATION_REPORT.md").write_text(
        render_reconciliation_report(result),
        encoding="utf-8",
    )
    print(f"evidence reconciliation written: {result['decision']}")


if __name__ == "__main__":
    main()
