from __future__ import annotations

import json
from pathlib import Path

from benchmarks.market.dataset import load_cases
from benchmarks.paired.config import load_frozen_config
from benchmarks.paired.contexts import AgentContextAdapter, RollingSummaryAdapter

from agent_context_engine import ContextMode

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_compact_context_meets_preregistered_rolling_summary_token_ratio(
    tmp_path: Path,
) -> None:
    config = load_frozen_config(REPOSITORY_ROOT / "benchmarks" / "paired")
    cases = load_cases(REPOSITORY_ROOT / "benchmarks" / "market" / "data" / "development.jsonl")
    rolling_adapter = RollingSummaryAdapter()
    compact_adapter = AgentContextAdapter(context_mode=ContextMode.COMPACT)
    rolling_tokens = 0
    compact_tokens = 0

    for case in cases:
        rolling = rolling_adapter.build(case, config, tmp_path / case.case_id / "rolling")
        compact = compact_adapter.build(case, config, tmp_path / case.case_id / "compact")
        rolling_tokens += rolling.estimated_tokens
        compact_tokens += compact.estimated_tokens
        assert compact.provenance_complete is bool(compact.evidence)
        assert "source_event_hash" not in compact.text

    assert len(cases) == 40
    assert compact_tokens / rolling_tokens <= 1.10


def test_published_end_to_end_p95_latency_ratio_is_within_successor_budget() -> None:
    analysis = json.loads(
        (REPOSITORY_ROOT / "benchmarks" / "paired" / "analysis" / "held_out.json").read_text(
            encoding="utf-8"
        )
    )
    ace_p95 = analysis["arms"]["agent_context_engine"]["end_to_end_ms"]["p95"]
    rolling_p95 = analysis["arms"]["rolling_summary"]["end_to_end_ms"]["p95"]

    assert ace_p95 / rolling_p95 <= 1.15
