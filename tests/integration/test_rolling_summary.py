from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from agent_context_engine import (
    AppendContext,
    IdentityScope,
    MemoryTrust,
    SourceType,
    SQLiteMemoryEngine,
)

BASE_TIME = datetime(2026, 8, 25, 9, 0, tzinfo=UTC)


def context(namespace: str) -> AppendContext:
    return AppendContext(
        scope=IdentityScope(namespace),
        actor_id="trusted-summary-adapter",
        source_type=SourceType.USER,
        trust=MemoryTrust.TRUSTED,
    )


def engine(tmp_path: Path, namespace: str = "org:acme/user:ada") -> SQLiteMemoryEngine:
    safe_namespace = namespace.replace(":", "-").replace("/", "-")
    return SQLiteMemoryEngine(
        tmp_path / "summary-ledger.sqlite3",
        tmp_path / f"summary-projection-{safe_namespace}.sqlite3",
        append_context=context(namespace),
    )


def test_rolling_summary_replaces_latest_state_without_erasing_history(tmp_path: Path) -> None:
    with engine(tmp_path) as memory:
        original = memory.remember_claim(
            subject_id="project:atlas",
            predicate="production_region",
            value="AWS eu-west-1",
            claim_id="atlas-region-eu",
            operation_id="atlas-region-original",
            valid_from=datetime(2026, 8, 1, tzinfo=UTC),
            event_time=BASE_TIME,
        )
        corrected = memory.correct_claim(
            original.claim_id,
            "AWS us-east-1",
            claim_id="atlas-region-us",
            operation_id="atlas-region-correction",
            valid_from=datetime(2026, 8, 20, tzinfo=UTC),
            event_time=BASE_TIME + timedelta(hours=1),
        )

        summary = memory.rolling_summary(subject_id="project:atlas")
        historical = memory.get_as_of(
            "project:atlas",
            "production_region",
            datetime(2026, 8, 10, tzinfo=UTC),
        )

    assert summary.entries == (corrected,)
    assert historical is not None and historical.claim_id == original.claim_id
    assert json.loads(summary.text) == {
        "rolling_summary": [
            {
                "predicate": "production_region",
                "subject_id": "project:atlas",
                "value": "AWS us-east-1",
                "value_type": "string",
            }
        ]
    }
    assert summary.estimated_tokens == (len(summary.text) + 3) // 4


def test_retraction_removes_entry_from_summary_but_not_temporal_history(tmp_path: Path) -> None:
    with engine(tmp_path) as memory:
        active = memory.remember_claim(
            subject_id="account:cedar",
            predicate="urgent_channel",
            value="Signal",
            operation_id="cedar-channel",
            valid_from=datetime(2000, 1, 1, tzinfo=UTC),
            event_time=BASE_TIME,
        )
        memory.retract_claim(
            active.claim_id,
            operation_id="cedar-channel-retracted",
            valid_from=datetime(2001, 1, 1, tzinfo=UTC),
            event_time=BASE_TIME + timedelta(hours=1),
        )

        assert memory.rolling_summary(subject_id="account:cedar").entries == ()
        prior = memory.get_as_of(
            "account:cedar", "urgent_channel", datetime(2000, 6, 1, tzinfo=UTC)
        )

    assert prior is not None and prior.claim_id == active.claim_id


def test_summary_is_namespace_scoped_sorted_bounded_and_rebuildable(tmp_path: Path) -> None:
    with engine(tmp_path, "org:acme/user:ada") as ada:
        for index, subject in enumerate(("project:zeta", "project:alpha", "project:beta")):
            ada.remember_claim(
                subject_id=subject,
                predicate="owner",
                value=f"owner-{index}",
                operation_id=f"ada-owner-{index}",
                valid_from=datetime(2000, 1, 1, tzinfo=UTC),
                event_time=BASE_TIME + timedelta(seconds=index),
            )
        before = ada.rolling_summary(max_entries=2)
        ada.rebuild()
        after = ada.rolling_summary(max_entries=2)

    with engine(tmp_path, "org:acme/user:grace") as grace:
        grace.remember_claim(
            subject_id="project:secret",
            predicate="owner",
            value="Grace",
            operation_id="grace-secret-owner",
            valid_from=datetime(2000, 1, 1, tzinfo=UTC),
            event_time=BASE_TIME,
        )
    with engine(tmp_path, "org:acme/user:ada") as ada:
        visible = ada.rolling_summary(max_entries=10)

    assert after == before
    assert [entry.subject_id for entry in before.entries] == ["project:alpha", "project:beta"]
    assert all(entry.namespace == "org:acme/user:ada" for entry in visible.entries)
    assert "project:secret" not in visible.text


@pytest.mark.parametrize("max_entries", [0, -1, 1001, True, 1.5])
def test_summary_rejects_invalid_entry_budgets(tmp_path: Path, max_entries: object) -> None:
    with engine(tmp_path) as memory, pytest.raises(ValueError, match="max_entries"):
        memory.rolling_summary(max_entries=max_entries)  # type: ignore[arg-type]
