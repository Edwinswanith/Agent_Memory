from __future__ import annotations

import inspect
import json
from collections import Counter
from pathlib import Path

from benchmarks.paired.model import ReferenceTaskModel
from benchmarks.successor.capture import run_capture
from benchmarks.successor.config import (
    load_successor_config,
    verify_successor_config,
    verify_successor_runtime_config,
)
from benchmarks.successor.dataset import (
    GENERAL_FAMILIES,
    load_runtime_cases,
    runtime_dataset_sha256,
)
from benchmarks.successor.reproduce import verify_successor_reproduction
from benchmarks.successor.scoring import (
    load_scoring_oracles,
    score_answer_blind,
    score_capture,
)

from agent_context_engine import ContextMode

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_successor_runtime_dataset_is_large_frozen_and_oracle_free() -> None:
    cases = load_runtime_cases(REPOSITORY_ROOT, split="development")

    assert len(cases) == 120
    assert Counter(case.family for case in cases) == Counter(
        {family: 20 for family in GENERAL_FAMILIES}
    )
    assert all(100 <= len(case.memories) <= 1_000 for case in cases)
    assert all(5 <= case.update_count <= 20 for case in cases)
    assert len({case.case_id for case in cases}) == 120
    manifest = json.loads(
        (REPOSITORY_ROOT / "benchmarks" / "successor" / "data" / "manifest.json").read_text(
            encoding="utf-8"
        )
    )
    assert runtime_dataset_sha256(cases) == manifest["runtime_sha256"]["development"]
    for case in cases:
        payload = case.to_runtime_payload()
        assert not {"expected", "expected_value", "answer_terms", "scoring"} & set(payload)


def test_same_entity_distractors_never_duplicate_the_target_subject() -> None:
    for split in ("training", "development", "sealed_final"):
        cases = load_runtime_cases(REPOSITORY_ROOT, split=split)
        for case in (item for item in cases if item.family == "same_entity_distractor"):
            target_prefix = f"{case.subject_id} deployment region is "
            collisions = [
                memory.memory_id
                for memory in case.memories
                if "-distractor-" in memory.memory_id and memory.text.startswith(target_prefix)
            ]
            assert collisions == []


def test_successor_temporal_case_uses_typed_as_of_query_and_historical_evidence(
    tmp_path: Path,
) -> None:
    config = load_successor_config(REPOSITORY_ROOT)
    temporal = next(
        case
        for case in load_runtime_cases(REPOSITORY_ROOT, split="development")
        if case.family == "temporal"
    )
    oracle = load_scoring_oracles(REPOSITORY_ROOT, split="development")[temporal.case_id]

    rolling = config.adapters["rolling_summary"].build(
        temporal, config.paired, tmp_path / "rolling"
    )
    ace = config.adapters["agent_context_engine"].build(temporal, config.paired, tmp_path / "ace")

    assert temporal.claim_query is not None
    assert temporal.claim_query.mode.value == "as_of"
    assert ace.evidence_ids == oracle.evidence_ids
    assert rolling.evidence_ids != oracle.evidence_ids
    assert not set(ace.evidence_ids) & set(oracle.forbidden_evidence_ids)


def test_successor_controls_are_frozen_and_both_memory_arms_are_compact() -> None:
    config = load_successor_config(REPOSITORY_ROOT)
    report = verify_successor_config(REPOSITORY_ROOT)

    assert config.paired.arms == ("no_memory", "rolling_summary", "agent_context_engine")
    assert config.paired.model == "gemini-3.5-flash-lite"
    assert config.paired.tools == ()
    assert config.context_mode is ContextMode.COMPACT
    assert report.config_sha256
    assert report.runtime_descriptor_sha256
    assert report.scorer_oracle_sha256


def test_runtime_config_verification_never_opens_scorer_oracles(monkeypatch) -> None:
    original_read_bytes = Path.read_bytes

    def guarded_read_bytes(path: Path) -> bytes:
        if path.name == "scorer-oracles.jsonl":
            raise AssertionError("runtime verifier opened scorer-only answers")
        return original_read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", guarded_read_bytes)

    report = verify_successor_runtime_config(REPOSITORY_ROOT)

    assert report.runtime_manifest_sha256


def test_successor_capture_is_oracle_free_and_scores_in_a_separate_pass(tmp_path: Path) -> None:
    cases = load_runtime_cases(REPOSITORY_ROOT, split="development")[:6]
    config = load_successor_config(REPOSITORY_ROOT)
    capture = run_capture(
        cases,
        config=config,
        model=ReferenceTaskModel(),
        work_root=tmp_path,
    )
    capture_source = inspect.getsource(run_capture)

    assert "scorer-oracles" not in capture_source
    assert "load_scoring_oracles" not in capture_source
    assert len(capture.runs) == 18
    assert all(not hasattr(run, "task_success") for run in capture.runs)

    oracles = load_scoring_oracles(REPOSITORY_ROOT, split="development")
    scored = score_capture(capture, cases=cases, oracles=oracles)
    assert len(scored.runs) == 18
    assert all(isinstance(run.task_success, bool) for run in scored.runs)
    assert "arm" not in inspect.signature(score_answer_blind).parameters


def test_successor_reference_and_manifests_reproduce_and_are_release_gates() -> None:
    report = verify_successor_reproduction(REPOSITORY_ROOT)
    makefile = (REPOSITORY_ROOT / "Makefile").read_text(encoding="utf-8")
    ci = (REPOSITORY_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    assert report["reference_cases"] == 12
    assert report["reference_runs"] == 36
    assert report["status"] == "verified"
    assert "successor-reproduce:" in makefile
    assert "$(MAKE) successor-reproduce" in makefile
    assert "make successor-reproduce" in ci


def test_successor_config_payload_declares_oracle_isolation() -> None:
    payload = json.loads(
        (REPOSITORY_ROOT / "benchmarks" / "successor" / "successor.json").read_text(
            encoding="utf-8"
        )
    )

    assert payload["runtime_may_load_scorer_oracles"] is False
    assert payload["sealed_final_oracle_access"] == "scorer_only"
