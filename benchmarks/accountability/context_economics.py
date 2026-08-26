"""Reproduce evidence-preserving context-economics measurements."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any

from agent_context_engine import ContextMode
from benchmarks.market.dataset import load_cases
from benchmarks.paired.config import load_frozen_config, verify_frozen_config
from benchmarks.paired.contexts import AgentContextAdapter, ContextPacket, RollingSummaryAdapter


class ContextEconomicsViolation(RuntimeError):
    """Raised when a saved economics artifact or its hard gates do not reproduce."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _arm_summary(packets: list[ContextPacket]) -> dict[str, int | float]:
    total_tokens = sum(packet.estimated_tokens for packet in packets)
    return {
        "context_tokens": total_tokens,
        "evidence_items": sum(len(packet.evidence_ids) for packet in packets),
        "mean_context_tokens": round(total_tokens / len(packets), 6),
        "utf8_bytes": sum(len(packet.text.encode("utf-8")) for packet in packets),
    }


def build_context_economics(repository_root: Path, *, work_root: Path) -> dict[str, Any]:
    """Measure compact context against rolling and audit modes under frozen controls."""

    paired_root = repository_root / "benchmarks" / "paired"
    development_path = repository_root / "benchmarks" / "market" / "data" / "development.jsonl"
    config = load_frozen_config(paired_root)
    frozen = verify_frozen_config(paired_root)
    cases = load_cases(development_path)
    rolling_adapter = RollingSummaryAdapter(context_mode=ContextMode.COMPACT)
    compact_adapter = AgentContextAdapter(context_mode=ContextMode.COMPACT)
    audit_adapter = AgentContextAdapter(context_mode=ContextMode.AUDIT)
    rolling_packets: list[ContextPacket] = []
    compact_packets: list[ContextPacket] = []
    audit_packets: list[ContextPacket] = []
    evidence_parity_cases = 0
    rolling_evidence_set_parity_cases = 0
    deterministic_compact_cases = 0
    duplicate_evidence_ids = 0
    pinned_constraint_losses = 0

    for case in cases:
        case_root = work_root / case.case_id
        rolling = rolling_adapter.build(case, config, case_root / "rolling")
        compact = compact_adapter.build(case, config, case_root / "compact")
        audit = audit_adapter.build(case, config, case_root / "audit")
        repeats = tuple(
            compact_adapter.build(case, config, case_root / f"compact-repeat-{index}")
            for index in range(3)
        )
        rolling_packets.append(rolling)
        compact_packets.append(compact)
        audit_packets.append(audit)
        evidence_parity_cases += compact.evidence_ids == audit.evidence_ids
        rolling_evidence_set_parity_cases += set(compact.evidence_ids) == set(rolling.evidence_ids)
        deterministic_compact_cases += all(packet.text == compact.text for packet in repeats)
        duplicate_evidence_ids += len(compact.evidence_ids) - len(set(compact.evidence_ids))
        pinned_constraint_losses += len(
            set(case.expected.pinned_constraints) - set(compact.pinned_constraints_present)
        )

    arms = {
        "agent_context_engine_audit": _arm_summary(audit_packets),
        "agent_context_engine_compact": _arm_summary(compact_packets),
        "rolling_summary": _arm_summary(rolling_packets),
    }
    rolling_tokens = int(arms["rolling_summary"]["context_tokens"])
    compact_tokens = int(arms["agent_context_engine_compact"]["context_tokens"])
    audit_tokens = int(arms["agent_context_engine_audit"]["context_tokens"])
    compact_to_rolling = compact_tokens / rolling_tokens
    compact_to_audit = compact_tokens / audit_tokens
    compact_instruction_copies = sum(
        packet.text.count('"instruction"') for packet in compact_packets
    )
    compact_full_provenance_fields = sum(
        packet.text.count("source_event_id") + packet.text.count("source_event_hash")
        for packet in compact_packets
    )
    gates = {
        "compact_to_rolling_context_tokens_lte_1_10": compact_to_rolling <= 1.10,
        "deterministic_compact_packets": deterministic_compact_cases == len(cases),
        "evidence_parity": evidence_parity_cases == len(cases),
        "no_compact_full_provenance": compact_full_provenance_fields == 0,
        "no_compact_instruction_duplication": compact_instruction_copies == 0,
        "no_duplicate_evidence": duplicate_evidence_ids == 0,
        "rolling_evidence_set_parity": rolling_evidence_set_parity_cases == len(cases),
        "zero_pinned_constraint_loss": pinned_constraint_losses == 0,
    }
    return {
        "accounting": {
            "context_tokens": "utf8_bytes_ceil_div_4",
            "model_facing_modes": {
                "agent_context_engine": "compact",
                "rolling_summary": "compact",
            },
            "provider_reported_input_tokens": "pending_live_eval",
            "stable_memory_safety_prefix": "system_prompt",
        },
        "arms": arms,
        "case_count": len(cases),
        "compact_full_provenance_fields": compact_full_provenance_fields,
        "compact_instruction_copies": compact_instruction_copies,
        "controls": {
            "config_sha256": frozen.config_sha256,
            "development_dataset_sha256": _sha256(development_path),
            "memory_context_token_ceiling": config.memory_context_token_ceiling,
            "system_prompt_sha256": frozen.system_prompt_sha256,
            "task_prompt_sha256": frozen.task_prompt_sha256,
        },
        "deterministic_compact_cases": deterministic_compact_cases,
        "duplicate_evidence_ids": duplicate_evidence_ids,
        "evidence_parity_cases": evidence_parity_cases,
        "gates": gates,
        "gates_passed": all(gates.values()),
        "pinned_constraint_losses": pinned_constraint_losses,
        "ratios": {
            "compact_to_audit_context_tokens": round(compact_to_audit, 6),
            "compact_to_rolling_context_tokens": round(compact_to_rolling, 6),
        },
        "rolling_evidence_set_parity_cases": rolling_evidence_set_parity_cases,
        "schema_version": "1",
        "split": "development",
    }


def _json_content(payload: dict[str, Any]) -> str:
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _markdown_content(payload: dict[str, Any]) -> str:
    arms = payload["arms"]
    ratios = payload["ratios"]
    lines = [
        "# Context economics report",
        "",
        "Development-only deterministic measurement under the frozen paired controls.",
        "Provider-reported tokens and provider cost remain pending the successor live evaluation.",
        "",
        "| Context arm | Total context tokens | Mean per task | UTF-8 bytes | Evidence items |",
        "|---|---:|---:|---:|---:|",
    ]
    for arm in (
        "rolling_summary",
        "agent_context_engine_compact",
        "agent_context_engine_audit",
    ):
        report = arms[arm]
        lines.append(
            f"| {arm} | {report['context_tokens']} | {report['mean_context_tokens']:.3f} | "
            f"{report['utf8_bytes']} | {report['evidence_items']} |"
        )
    lines.extend(
        [
            "",
            f"Compact / rolling token ratio: **{ratios['compact_to_rolling_context_tokens']:.3f}**",
            f"Compact / audit token ratio: **{ratios['compact_to_audit_context_tokens']:.3f}**",
            "",
            f"Evidence parity: {payload['evidence_parity_cases']}/{payload['case_count']}",
            f"Rolling baseline evidence-set parity: "
            f"{payload['rolling_evidence_set_parity_cases']}/"
            f"{payload['case_count']}",
            f"Deterministic compact packets: {payload['deterministic_compact_cases']}/"
            f"{payload['case_count']}",
            f"Pinned-constraint losses: {payload['pinned_constraint_losses']}",
            f"Duplicate evidence IDs: {payload['duplicate_evidence_ids']}",
            f"Full provenance fields in compact packets: "
            f"{payload['compact_full_provenance_fields']}",
            f"Repeated safety instructions in compact packets: "
            f"{payload['compact_instruction_copies']}",
            "",
            f"Deterministic gates: **{'PASS' if payload['gates_passed'] else 'FAIL'}**",
            "",
            "This is a context-construction result, not live model-performance evidence.",
        ]
    )
    return "\n".join(lines) + "\n"


def _artifact_paths(repository_root: Path) -> tuple[Path, Path]:
    root = repository_root / "benchmarks" / "accountability" / "economics"
    return root / "context-economics.json", root / "CONTEXT_ECONOMICS_REPORT.md"


def write_context_economics(repository_root: Path) -> dict[str, Any]:
    output, report = _artifact_paths(repository_root)
    with tempfile.TemporaryDirectory(prefix="ace-context-economics-") as temporary:
        payload = build_context_economics(repository_root, work_root=Path(temporary))
    if not payload["gates_passed"]:
        raise ContextEconomicsViolation("one or more context-economics gates failed")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(_json_content(payload), encoding="utf-8")
    report.write_text(_markdown_content(payload), encoding="utf-8")
    return payload


def verify_context_economics(repository_root: Path) -> dict[str, Any]:
    output, report = _artifact_paths(repository_root)
    with tempfile.TemporaryDirectory(prefix="ace-context-economics-") as temporary:
        payload = build_context_economics(repository_root, work_root=Path(temporary))
    if not payload["gates_passed"]:
        raise ContextEconomicsViolation("one or more context-economics gates failed")
    if not output.is_file() or output.read_text(encoding="utf-8") != _json_content(payload):
        raise ContextEconomicsViolation("saved context-economics JSON differs from reproduction")
    if not report.is_file() or report.read_text(encoding="utf-8") != _markdown_content(payload):
        raise ContextEconomicsViolation("saved context-economics report differs from reproduction")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    repository_root = Path(__file__).resolve().parents[2]
    payload = (
        verify_context_economics(repository_root)
        if args.check
        else write_context_economics(repository_root)
    )
    print(
        "context economics reproduced: "
        f"compact/rolling={payload['ratios']['compact_to_rolling_context_tokens']:.3f}"
    )


if __name__ == "__main__":
    main()
