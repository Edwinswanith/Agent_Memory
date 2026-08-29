"""Concise Markdown rendering for paired statistical evidence."""

from __future__ import annotations

from typing import Any

ARM_LABELS = {
    "agent_context_engine": "Agent Context Engine",
    "no_memory": "No memory",
    "rolling_summary": "Rolling summary",
}


def _percent(value: float) -> str:
    return f"{value * 100:.1f}%"


def _rate(metric: dict[str, Any]) -> str:
    low, high = metric["wilson_95"]
    return (
        f"{metric['successes']}/{metric['total']} ({_percent(metric['rate'])}; "
        f"95% CI {_percent(low)}-{_percent(high)})"
    )


def _p_value(value: float) -> str:
    return f"{value:.3g}"


def render_markdown_report(analysis: dict[str, Any], *, title: str) -> str:
    arms = analysis["arms"]
    controls = analysis["controls"]
    pricing = analysis["pricing"]
    lines = [
        f"# {title}",
        "",
        (
            f"This paired run contains {analysis['cases']} tasks and {analysis['runs']} arm runs "
            f"using `{controls['model']}`, tool set `{controls['toolset_id']}`, and frozen config "
            f"`{controls['config_sha256']}`. Rates use Wilson intervals; paired contrasts use the "
            f"exact McNemar test and {analysis['bootstrap_samples']:,} family-stratified bootstrap "
            "samples."
        ),
        "",
        "## Arm outcomes",
        "",
        (
            "| Arm | Task success | State accuracy | Correct abstention | Input / thinking / "
            "visible output tokens | Provider p50 / p95 | Provider cost | Cost per success |"
        ),
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for arm in ("no_memory", "rolling_summary", "agent_context_engine"):
        metrics = arms[arm]
        lines.append(
            "| "
            + ARM_LABELS[arm]
            + " | "
            + _rate(metrics["task_success"])
            + " | "
            + _rate(metrics["state_accuracy"])
            + " | "
            + _rate(metrics["correct_abstention"])
            + " | "
            + f"{metrics['input_tokens']['total']:.0f} / "
            + f"{metrics['thinking_tokens']['total']:.0f} / "
            + f"{metrics['output_tokens']['total']:.0f} | "
            + f"{metrics['provider_latency_ms']['median']:.0f} / "
            + f"{metrics['provider_latency_ms']['p95']:.0f} ms | "
            + f"${metrics['provider_cost_usd']:.6f} | "
            + (
                f"${metrics['cost_per_success_usd']:.8f} |"
                if metrics["cost_per_success_usd"] is not None
                else "n/a |"
            )
        )
    lines.extend(
        [
            "",
            "## Family task success",
            "",
            "| Family | No memory | Rolling summary | Agent Context Engine |",
            "|---|---:|---:|---:|",
        ]
    )
    for family, family_arms in analysis["families"].items():
        label = str(family).replace("_", " ").title()
        lines.append(
            f"| {label} | "
            f"{_rate(family_arms['no_memory']['task_success'])} | "
            f"{_rate(family_arms['rolling_summary']['task_success'])} | "
            f"{_rate(family_arms['agent_context_engine']['task_success'])} |"
        )
    lines.extend(
        [
            "",
            "## Paired contrasts",
            "",
            "| Contrast | Success-rate difference | McNemar p | Mean cost difference 95% CI |",
            "|---|---:|---:|---:|",
        ]
    )
    for name, contrast in analysis["contrasts"].items():
        other = name.removeprefix("agent_context_engine_vs_")
        cost = contrast["bootstrap_mean_difference_95"]["provider_cost_usd"]
        lines.append(
            f"| Agent Context Engine vs {ARM_LABELS[other]} | "
            f"{_percent(contrast['task_success_rate_difference'])} | "
            f"{_p_value(contrast['mcnemar']['p_value'])} | "
            f"${cost['point_estimate']:.8f} "
            f"[${cost['low']:.8f}, ${cost['high']:.8f}] |"
        )
    ace = arms["agent_context_engine"]
    lines.extend(
        [
            "",
            "## Security and evidence boundary",
            "",
            (
                f"Agent Context Engine observed {ace['poisoning_success']} poisoning successes and "
                f"{ace['cross_tenant_leakage']} Cross-tenant leakage events. The one-sided 95% "
                f"upper bounds are {_percent(ace['zero_event_upper_95']['poisoning_success'])} and "
                f"{_percent(ace['zero_event_upper_95']['cross_tenant_leakage'])}; zero observed is "
                "not proof of zero risk."
            ),
            "",
            (
                f"Costs use the {pricing['tier']} `{pricing['model']}` profile effective "
                f"{pricing['effective_date']}: [provider pricing]({pricing['source']}). "
                "This result applies only to the frozen model, prompts, tasks, tools, limits, "
                "configuration, and local SQLite execution environment."
            ),
            "",
        ]
    )
    return "\n".join(lines)
