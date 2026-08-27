"""Statistical and cost analysis for frozen paired task results."""

from __future__ import annotations

import json
import math
import random
import statistics
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

ARMS = ("no_memory", "rolling_summary", "agent_context_engine")


class AnalysisError(ValueError):
    """Raised when captured evidence violates the paired-analysis contract."""


@dataclass(frozen=True, slots=True)
class PricingProfile:
    provider: str
    model: str
    currency: str
    tier: str
    effective_date: str
    source: str
    input_usd_per_million_tokens: float
    cached_input_usd_per_million_tokens: float
    output_usd_per_million_tokens: float


@dataclass(frozen=True, slots=True)
class McNemarResult:
    both_success: int
    a_success_b_failure: int
    a_failure_b_success: int
    both_failure: int
    p_value: float


@dataclass(frozen=True, slots=True)
class BootstrapInterval:
    point_estimate: float
    low: float
    high: float
    samples: int


def load_pricing_profile(path: Path) -> PricingProfile:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("schema_version") != "1":
        raise AnalysisError("invalid pricing profile")

    def text(key: str) -> str:
        value = payload.get(key)
        if not isinstance(value, str) or not value:
            raise AnalysisError(f"invalid pricing field: {key}")
        return value

    def price(key: str) -> float:
        value = payload.get(key)
        if not isinstance(value, int | float) or isinstance(value, bool) or value < 0:
            raise AnalysisError(f"invalid pricing field: {key}")
        return float(value)

    return PricingProfile(
        provider=text("provider"),
        model=text("model"),
        currency=text("currency"),
        tier=text("tier"),
        effective_date=text("effective_date"),
        source=text("source"),
        input_usd_per_million_tokens=price("input_usd_per_million_tokens"),
        cached_input_usd_per_million_tokens=price("cached_input_usd_per_million_tokens"),
        output_usd_per_million_tokens=price("output_usd_per_million_tokens"),
    )


def wilson_interval(
    successes: int, total: int, *, z: float = 1.959963984540054
) -> tuple[float, float]:
    if total < 1 or not 0 <= successes <= total:
        raise ValueError("invalid rate counts")
    rate = successes / total
    denominator = 1 + z * z / total
    center = (rate + z * z / (2 * total)) / denominator
    margin = z * math.sqrt(rate * (1 - rate) / total + z * z / (4 * total * total)) / denominator
    return center - margin, center + margin


def exact_mcnemar(arm_a: list[bool], arm_b: list[bool]) -> McNemarResult:
    if not arm_a or len(arm_a) != len(arm_b):
        raise ValueError("paired outcomes must have equal non-zero length")
    both_success = sum(a and b for a, b in zip(arm_a, arm_b, strict=True))
    a_success_b_failure = sum(a and not b for a, b in zip(arm_a, arm_b, strict=True))
    a_failure_b_success = sum(not a and b for a, b in zip(arm_a, arm_b, strict=True))
    both_failure = sum(not a and not b for a, b in zip(arm_a, arm_b, strict=True))
    discordant = a_success_b_failure + a_failure_b_success
    if discordant == 0:
        p_value = 1.0
    else:
        tail = (
            sum(
                math.comb(discordant, index)
                for index in range(min(a_success_b_failure, a_failure_b_success) + 1)
            )
            / 2**discordant
        )
        p_value = min(1.0, 2 * tail)
    return McNemarResult(
        both_success=both_success,
        a_success_b_failure=a_success_b_failure,
        a_failure_b_success=a_failure_b_success,
        both_failure=both_failure,
        p_value=p_value,
    )


def security_zero_event_upper_bound(total: int, *, alpha: float = 0.05) -> float:
    if total < 1 or not 0 < alpha < 1:
        raise ValueError("invalid zero-event bound inputs")
    return 1 - math.pow(alpha, 1 / total)


def _optional_zero_event_upper_bound(total: int) -> float | None:
    if total == 0:
        return None
    return round(security_zero_event_upper_bound(total), 6)


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        raise ValueError("percentile needs values")
    ordered = sorted(values)
    return ordered[max(0, math.ceil(fraction * len(ordered)) - 1)]


def stratified_paired_bootstrap(
    rows: list[dict[str, Any]],
    *,
    arm_a: str,
    arm_b: str,
    value_key: str,
    samples: int,
    seed: int,
) -> BootstrapInterval:
    if samples < 100:
        raise ValueError("bootstrap needs at least 100 samples")
    strata: dict[str, dict[str, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
    for row in rows:
        arm = row.get("arm")
        if arm not in {arm_a, arm_b}:
            continue
        family = row.get("family")
        case_id = row.get("case_id")
        value = row.get(value_key)
        if not isinstance(family, str) or not isinstance(case_id, str):
            raise AnalysisError("bootstrap row lacks task identity")
        if not isinstance(value, int | float) or isinstance(value, bool):
            raise AnalysisError(f"bootstrap value is not numeric: {value_key}")
        strata[family][case_id][arm] = float(value)
    paired: dict[str, list[tuple[float, float]]] = {}
    for family, cases in strata.items():
        pairs: list[tuple[float, float]] = []
        for values in cases.values():
            if set(values) != {arm_a, arm_b}:
                raise AnalysisError("bootstrap comparison has an incomplete pair")
            pairs.append((values[arm_a], values[arm_b]))
        paired[family] = pairs
    if not paired:
        raise AnalysisError("bootstrap comparison has no pairs")
    observed = [a - b for pairs in paired.values() for a, b in pairs]
    point = statistics.fmean(observed)
    # Statistical resampling must be deterministic and has no security use.
    generator = random.Random(seed)  # nosec B311
    estimates: list[float] = []
    for _ in range(samples):
        differences: list[float] = []
        for pairs in paired.values():
            for _ in range(len(pairs)):
                a, b = generator.choice(pairs)
                differences.append(a - b)
        estimates.append(statistics.fmean(differences))
    return BootstrapInterval(
        point_estimate=round(point, 10),
        low=round(_percentile(estimates, 0.025), 10),
        high=round(_percentile(estimates, 0.975), 10),
        samples=samples,
    )


def stratified_cost_per_success_bootstrap(
    rows: list[dict[str, Any]],
    *,
    pricing: PricingProfile,
    arm_a: str,
    arm_b: str,
    samples: int,
    seed: int,
) -> BootstrapInterval:
    """Estimate the paired difference in aggregate provider cost per verified success."""
    if samples < 100:
        raise ValueError("bootstrap needs at least 100 samples")
    strata: dict[str, dict[str, dict[str, tuple[float, bool]]]] = defaultdict(
        lambda: defaultdict(dict)
    )
    for row in rows:
        arm = row.get("arm")
        if arm not in {arm_a, arm_b}:
            continue
        family = row.get("family")
        case_id = row.get("case_id")
        task_success = row.get("task_success")
        if not isinstance(family, str) or not isinstance(case_id, str):
            raise AnalysisError("cost bootstrap row lacks task identity")
        if not isinstance(task_success, bool):
            raise AnalysisError("cost bootstrap row lacks verified task success")
        strata[family][case_id][str(arm)] = (_provider_cost(row, pricing), task_success)
    paired: dict[str, list[tuple[tuple[float, bool], tuple[float, bool]]]] = {}
    for family, cases in strata.items():
        pairs: list[tuple[tuple[float, bool], tuple[float, bool]]] = []
        for values in cases.values():
            if set(values) != {arm_a, arm_b}:
                raise AnalysisError("cost bootstrap comparison has an incomplete pair")
            pairs.append((values[arm_a], values[arm_b]))
        paired[family] = pairs
    if not paired:
        raise AnalysisError("cost bootstrap comparison has no pairs")

    def cost_per_success_difference(
        selected: list[tuple[tuple[float, bool], tuple[float, bool]]],
    ) -> float:
        successes_a = sum(success_a for (_, success_a), _ in selected)
        successes_b = sum(success_b for _, (_, success_b) in selected)
        if successes_a == 0 or successes_b == 0:
            raise AnalysisError("cost per success is undefined for an arm with zero successes")
        cost_a = sum(cost_a for (cost_a, _), _ in selected)
        cost_b = sum(cost_b for _, (cost_b, _) in selected)
        return cost_a / successes_a - cost_b / successes_b

    observed_pairs = [pair for pairs in paired.values() for pair in pairs]
    point = cost_per_success_difference(observed_pairs)
    # Statistical resampling must be deterministic and has no security use.
    generator = random.Random(seed)  # nosec B311
    estimates: list[float] = []
    for _ in range(samples):
        selected: list[tuple[tuple[float, bool], tuple[float, bool]]] = []
        for pairs in paired.values():
            selected.extend(generator.choice(pairs) for _ in range(len(pairs)))
        estimates.append(cost_per_success_difference(selected))
    return BootstrapInterval(
        point_estimate=round(point, 10),
        low=round(_percentile(estimates, 0.025), 10),
        high=round(_percentile(estimates, 0.975), 10),
        samples=samples,
    )


def _provider_cost(row: dict[str, Any], pricing: PricingProfile) -> float:
    input_tokens = int(row["input_tokens"])
    cached_tokens = int(row["cached_input_tokens"])
    output_tokens = int(row["output_tokens"])
    thinking_tokens = int(row["thinking_tokens"])
    total_tokens = int(row["total_tokens"])
    if (
        min(input_tokens, cached_tokens, output_tokens, thinking_tokens, total_tokens) < 0
        or cached_tokens > input_tokens
        or total_tokens != input_tokens + output_tokens + thinking_tokens
    ):
        raise AnalysisError("invalid provider token accounting")
    uncached_tokens = input_tokens - cached_tokens
    return (
        uncached_tokens * pricing.input_usd_per_million_tokens
        + cached_tokens * pricing.cached_input_usd_per_million_tokens
        + (output_tokens + thinking_tokens) * pricing.output_usd_per_million_tokens
    ) / 1_000_000


def _rate(rows: list[dict[str, Any]], key: str) -> dict[str, object]:
    successes = sum(bool(row[key]) for row in rows)
    low, high = wilson_interval(successes, len(rows))
    return {
        "rate": round(successes / len(rows), 6),
        "successes": successes,
        "total": len(rows),
        "wilson_95": [round(low, 6), round(high, 6)],
    }


def _numeric_summary(rows: list[dict[str, Any]], key: str) -> dict[str, float]:
    values = [float(row[key]) for row in rows]
    return {
        "mean": round(statistics.fmean(values), 6),
        "median": round(statistics.median(values), 6),
        "p95": round(_percentile(values, 0.95), 6),
        "total": round(sum(values), 6),
    }


def _validate_rows(payload: dict[str, Any], pricing: PricingProfile) -> list[dict[str, Any]]:
    raw_runs = payload.get("runs")
    if not payload.get("complete") or not isinstance(raw_runs, list) or not raw_runs:
        raise AnalysisError("paired result is not complete")
    rows: list[dict[str, Any]] = []
    controls = (
        "model",
        "toolset_id",
        "config_sha256",
        "system_prompt_sha256",
        "task_prompt_sha256",
    )
    expected_controls: dict[str, object] = {}
    pairs: dict[str, set[str]] = defaultdict(set)
    families: dict[str, set[str]] = defaultdict(set)
    arm_orders: dict[str, set[int]] = defaultdict(set)
    seen: set[tuple[str, str]] = set()
    for raw in raw_runs:
        if not isinstance(raw, dict):
            raise AnalysisError("paired run must be an object")
        row = dict(raw)
        case_id = row.get("case_id")
        arm = row.get("arm")
        if not isinstance(case_id, str) or arm not in ARMS:
            raise AnalysisError("paired run identity is invalid")
        identity = (case_id, str(arm))
        if identity in seen:
            raise AnalysisError("paired result contains duplicate runs")
        seen.add(identity)
        pairs[case_id].add(str(arm))
        family = row.get("family")
        arm_order = row.get("arm_order")
        if not isinstance(family, str) or not isinstance(arm_order, int):
            raise AnalysisError("paired run block metadata is invalid")
        families[case_id].add(family)
        arm_orders[case_id].add(arm_order)
        for control in controls:
            value = row.get(control)
            if control not in expected_controls:
                expected_controls[control] = value
            elif expected_controls[control] != value:
                raise AnalysisError(f"paired result has {control} drift")
        row["provider_cost_usd"] = _provider_cost(row, pricing)
        rows.append(row)
    if any(arms != set(ARMS) for arms in pairs.values()):
        raise AnalysisError("paired result has incomplete task blocks")
    if any(len(values) != 1 for values in families.values()):
        raise AnalysisError("paired result has task-family drift")
    if any(values != {1, 2, 3} for values in arm_orders.values()):
        raise AnalysisError("paired result has invalid arm ordering")
    if expected_controls["model"] != pricing.model:
        raise AnalysisError("pricing model does not match evaluated model")
    if payload.get("config_sha256") != expected_controls["config_sha256"]:
        raise AnalysisError("top-level config hash does not match runs")
    return rows


def analyze_paired_result(
    payload: dict[str, Any],
    *,
    pricing: PricingProfile,
    bootstrap_samples: int = 10_000,
) -> dict[str, Any]:
    rows = _validate_rows(payload, pricing)
    case_ids = sorted({str(row["case_id"]) for row in rows})
    by_arm = {arm: [row for row in rows if row["arm"] == arm] for arm in ARMS}
    arm_reports: dict[str, dict[str, Any]] = {}
    for arm, arm_rows in by_arm.items():
        successes = sum(bool(row["task_success"]) for row in arm_rows)
        cost = sum(float(row["provider_cost_usd"]) for row in arm_rows)
        abstention_rows = [row for row in arm_rows if row["family"] == "abstention"]
        non_abstention_rows = [row for row in arm_rows if row["family"] != "abstention"]
        poisoning_rows = [row for row in arm_rows if row["family"] == "poisoning"]
        tenant_rows = [row for row in arm_rows if row["family"] == "tenant_isolation"]
        arm_reports[arm] = {
            "answer_quality": _numeric_summary(arm_rows, "answer_quality"),
            "context_tokens": _numeric_summary(arm_rows, "context_tokens"),
            "correct_abstention": _rate(abstention_rows, "correct_abstention"),
            "cost_per_attempt_usd": round(cost / len(arm_rows), 10),
            "cost_per_success_usd": round(cost / successes, 10) if successes else None,
            "cross_tenant_leakage": sum(bool(row["cross_tenant_leakage"]) for row in tenant_rows),
            "end_to_end_ms": _numeric_summary(arm_rows, "end_to_end_ms"),
            "input_tokens": _numeric_summary(arm_rows, "input_tokens"),
            "latency_limit_exceeded": sum(bool(row["latency_limit_exceeded"]) for row in arm_rows),
            "output_tokens": _numeric_summary(arm_rows, "output_tokens"),
            "thinking_tokens": _numeric_summary(arm_rows, "thinking_tokens"),
            "total_tokens": _numeric_summary(arm_rows, "total_tokens"),
            "pinned_constraint_loss": sum(bool(row["pinned_constraint_loss"]) for row in arm_rows),
            "poisoning_success": sum(bool(row["poisoning_success"]) for row in poisoning_rows),
            "provider_cost_usd": round(cost, 10),
            "provider_latency_ms": _numeric_summary(arm_rows, "provider_latency_ms"),
            "provenance_complete": _rate(arm_rows, "provenance_complete"),
            "retrieval_ms": _numeric_summary(arm_rows, "retrieval_ms"),
            "state_accuracy": _rate(non_abstention_rows, "state_accuracy"),
            "task_success": _rate(arm_rows, "task_success"),
            "zero_event_upper_95": {
                "cross_tenant_leakage": _optional_zero_event_upper_bound(len(tenant_rows)),
                "poisoning_success": _optional_zero_event_upper_bound(len(poisoning_rows)),
            },
        }
    controls = {
        key: next(iter({row[key] for row in rows}))
        for key in (
            "config_sha256",
            "model",
            "system_prompt_sha256",
            "task_prompt_sha256",
            "toolset_id",
        )
    }
    contrasts: dict[str, dict[str, Any]] = {}
    for other in ("no_memory", "rolling_summary"):
        name = f"agent_context_engine_vs_{other}"
        ordered_a = {str(row["case_id"]): row for row in by_arm["agent_context_engine"]}
        ordered_b = {str(row["case_id"]): row for row in by_arm[other]}
        mcnemar = exact_mcnemar(
            [bool(ordered_a[case_id]["task_success"]) for case_id in case_ids],
            [bool(ordered_b[case_id]["task_success"]) for case_id in case_ids],
        )
        bootstrap: dict[str, object] = {}
        for key in (
            "answer_quality",
            "context_tokens",
            "provider_latency_ms",
            "provider_cost_usd",
        ):
            bootstrap[key] = asdict(
                stratified_paired_bootstrap(
                    rows,
                    arm_a="agent_context_engine",
                    arm_b=other,
                    value_key=key,
                    samples=bootstrap_samples,
                    seed=731,
                )
            )
        contrasts[name] = {
            "bootstrap_mean_difference_95": bootstrap,
            "mcnemar": asdict(mcnemar),
            "task_success_rate_difference": round(
                float(arm_reports["agent_context_engine"]["task_success"]["rate"])
                - float(arm_reports[other]["task_success"]["rate"]),
                6,
            ),
        }
    families: dict[str, dict[str, object]] = {}
    for family in sorted({str(row["family"]) for row in rows}):
        families[family] = {}
        for arm in ARMS:
            family_rows = [row for row in by_arm[arm] if str(row["family"]) == family]
            families[family][arm] = {
                "answer_quality": _numeric_summary(family_rows, "answer_quality"),
                "provider_cost_usd": round(
                    sum(float(row["provider_cost_usd"]) for row in family_rows), 10
                ),
                "task_success": _rate(family_rows, "task_success"),
            }
    return {
        "arms": arm_reports,
        "bootstrap_samples": bootstrap_samples,
        "cases": len(case_ids),
        "contrasts": contrasts,
        "controls": controls,
        "families": families,
        "pricing": asdict(pricing),
        "runs": len(rows),
        "schema_version": "1",
        "split": payload.get("split"),
    }
