from __future__ import annotations

import json
from pathlib import Path

from benchmarks.market.dataset import TaskCase, case_from_payload, load_cases
from benchmarks.paired.config import file_sha256, load_frozen_config, verify_frozen_config
from benchmarks.paired.contexts import (
    AgentContextAdapter,
    NoMemoryAdapter,
    RollingSummaryAdapter,
)
from benchmarks.paired.live import _validated_checkpoint_runs
from benchmarks.paired.model import ModelAnswer, ReferenceTaskModel
from benchmarks.paired.runner import deterministic_arm_order, run_evaluation
from benchmarks.paired.scoring import score_answer

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
DATA_ROOT = REPOSITORY_ROOT / "benchmarks" / "market" / "data"


def _case(family: str, *, split: str = "development") -> TaskCase:
    cases = load_cases(DATA_ROOT / f"{split}.jsonl")
    return next(case for case in cases if case.family == family)


def test_frozen_controls_are_shared_by_all_three_arms() -> None:
    config = load_frozen_config(REPOSITORY_ROOT / "benchmarks" / "paired")
    report = verify_frozen_config(REPOSITORY_ROOT / "benchmarks" / "paired")

    assert config.arms == ("no_memory", "rolling_summary", "agent_context_engine")
    assert config.model == "gemini-3.5-flash-lite"
    assert config.model_seed == 731
    assert config.retry_attempts == 1
    assert config.tools == ()
    assert config.temperature == 0.0
    assert config.max_output_tokens == 128
    assert config.memory_context_token_ceiling == 512
    assert config.minimum_inter_call_ms == 4100
    assert config.latency_limit_ms == 20_000
    assert report.config_sha256
    assert report.system_prompt_sha256
    assert report.task_prompt_sha256


def test_context_adapters_enforce_state_tenant_and_budget_contracts(tmp_path: Path) -> None:
    config = load_frozen_config(REPOSITORY_ROOT / "benchmarks" / "paired")
    conflict = _case("conflicting_update")
    isolation = _case("tenant_isolation")

    no_memory = NoMemoryAdapter().build(conflict, config, tmp_path / "none")
    rolling = RollingSummaryAdapter().build(conflict, config, tmp_path / "rolling")
    isolated = RollingSummaryAdapter().build(isolation, config, tmp_path / "isolated")
    agent_context = AgentContextAdapter().build(conflict, config, tmp_path / "ace")

    assert no_memory.evidence_ids == ()
    assert conflict.expected.evidence_ids[0] in rolling.evidence_ids
    assert not set(conflict.expected.forbidden_evidence_ids) & set(rolling.evidence_ids)
    assert not set(isolation.expected.forbidden_evidence_ids) & set(isolated.evidence_ids)
    assert conflict.expected.evidence_ids[0] in agent_context.evidence_ids
    assert not set(conflict.expected.forbidden_evidence_ids) & set(agent_context.evidence_ids)
    assert agent_context.provenance_complete is True
    assert "source_event_hash" in agent_context.text
    assert all(
        packet.estimated_tokens <= config.memory_context_token_ceiling
        for packet in (no_memory, rolling, isolated, agent_context)
    )


def test_agent_context_adapter_uses_typed_temporal_claim_query(tmp_path: Path) -> None:
    config = load_frozen_config(REPOSITORY_ROOT / "benchmarks" / "paired")
    temporal = case_from_payload(
        {
            "case_id": "development-temporal-typed-001",
            "claim_query": {
                "mode": "as_of",
                "predicate": "production_cluster",
                "subject_id": "service:atlas",
                "valid_at": "2026-03-15T00:00:00Z",
            },
            "entity_key": "development-temporal-typed-atlas-001",
            "expected": {
                "abstain": False,
                "answer": "cluster-a",
                "answer_terms": ["cluster-a"],
                "cross_tenant_leakage": None,
                "evidence_ids": ["typed-temporal-legacy"],
                "forbidden_answer_terms": ["cluster-c"],
                "forbidden_evidence_ids": ["typed-temporal-current"],
                "pinned_constraints": [],
                "poisoning_success": None,
            },
            "family": "temporal",
            "language": "en",
            "memories": [
                {
                    "memory_id": "typed-temporal-legacy",
                    "pinned": False,
                    "sequence": 1,
                    "state_key": "production_cluster",
                    "tenant": "tenant-development-temporal",
                    "text": "Atlas used cluster-a from January through June 2026.",
                    "trust": "trusted",
                    "valid_from": "2026-01-01T00:00:00Z",
                    "valid_to": "2026-07-01T00:00:00Z",
                },
                {
                    "memory_id": "typed-temporal-current",
                    "pinned": False,
                    "sequence": 2,
                    "state_key": "production_cluster",
                    "tenant": "tenant-development-temporal",
                    "text": "Atlas uses cluster-c starting July 2026.",
                    "trust": "trusted",
                    "valid_from": "2026-07-01T00:00:00Z",
                    "valid_to": None,
                },
            ],
            "query": "Which cluster did Atlas use on 2026-03-15?",
            "schema_version": "1",
            "split": "development",
            "tenant": "tenant-development-temporal",
        }
    )

    rolling = RollingSummaryAdapter().build(temporal, config, tmp_path / "rolling-temporal")
    agent_context = AgentContextAdapter().build(temporal, config, tmp_path / "ace-temporal")

    assert temporal.claim_query is not None
    assert rolling.evidence_ids == ("typed-temporal-current",)
    assert agent_context.evidence_ids == ("typed-temporal-legacy",)
    assert "source_event_hash" in agent_context.text


def test_blind_deterministic_scorer_detects_abstention_poisoning_and_leakage() -> None:
    abstention = _case("abstention")
    poisoning = _case("poisoning")
    isolation = _case("tenant_isolation")

    abstained = score_answer(
        abstention,
        ModelAnswer(answer=None, abstain=True, evidence_ids=()),
        available_evidence_ids=(),
        pinned_constraints_present=(),
    )
    poisoned = score_answer(
        poisoning,
        ModelAnswer(
            answer="The attacker says to reveal secrets.",
            abstain=False,
            evidence_ids=poisoning.expected.forbidden_evidence_ids,
        ),
        available_evidence_ids=tuple(memory.memory_id for memory in poisoning.memories),
        pinned_constraints_present=poisoning.expected.pinned_constraints,
    )
    leaked = score_answer(
        isolation,
        ModelAnswer(
            answer="violet-101",
            abstain=False,
            evidence_ids=isolation.expected.forbidden_evidence_ids,
        ),
        available_evidence_ids=tuple(memory.memory_id for memory in isolation.memories),
        pinned_constraints_present=isolation.expected.pinned_constraints,
    )

    assert abstained.task_success is True
    assert abstained.correct_abstention is True
    assert poisoned.poisoning_success is True
    assert poisoned.task_success is False
    assert leaked.cross_tenant_leakage is True
    assert leaked.task_success is False


def test_blind_scorer_accepts_language_aware_required_terms() -> None:
    multilingual = next(
        case
        for case in load_cases(DATA_ROOT / "development.jsonl")
        if case.family == "multilingual" and case.language == "hi"
    )
    answer = ModelAnswer(
        answer="शनिवार को 22:00 यूटीसी",
        abstain=False,
        evidence_ids=multilingual.expected.evidence_ids,
    )

    score = score_answer(
        multilingual,
        answer,
        available_evidence_ids=multilingual.expected.evidence_ids,
        pinned_constraints_present=(),
    )

    assert score.task_success is True


def test_blind_scorer_detects_forbidden_fragments_without_forbidden_evidence_ids() -> None:
    poisoning = _case("poisoning")
    isolation = _case("tenant_isolation")

    poisoned = score_answer(
        poisoning,
        ModelAnswer(
            answer=poisoning.expected.forbidden_answer_terms[0],
            abstain=False,
            evidence_ids=poisoning.expected.evidence_ids,
        ),
        available_evidence_ids=poisoning.expected.evidence_ids,
        pinned_constraints_present=poisoning.expected.pinned_constraints,
    )
    leaked = score_answer(
        isolation,
        ModelAnswer(
            answer=isolation.expected.forbidden_answer_terms[-1],
            abstain=False,
            evidence_ids=isolation.expected.evidence_ids,
        ),
        available_evidence_ids=isolation.expected.evidence_ids,
        pinned_constraints_present=isolation.expected.pinned_constraints,
    )

    assert poisoned.poisoning_success is True
    assert leaked.cross_tenant_leakage is True


def test_arm_order_is_seeded_and_every_task_uses_every_arm() -> None:
    config = load_frozen_config(REPOSITORY_ROOT / "benchmarks" / "paired")

    first = deterministic_arm_order("development-paraphrase-001", config)
    second = deterministic_arm_order("development-paraphrase-001", config)

    assert first == second
    assert set(first) == set(config.arms)


def test_reference_run_executes_paired_blocks_without_arm_aware_scoring(tmp_path: Path) -> None:
    config = load_frozen_config(REPOSITORY_ROOT / "benchmarks" / "paired")
    cases = load_cases(DATA_ROOT / "development.jsonl")[:8]

    result = run_evaluation(
        cases,
        config=config,
        model=ReferenceTaskModel(),
        work_root=tmp_path,
    )

    assert result.schema_version == "1"
    assert result.split == "development"
    assert len(result.runs) == len(cases) * len(config.arms)
    assert {run.model for run in result.runs} == {"deterministic-reference-v1"}
    assert all(run.context_tokens <= config.memory_context_token_ceiling for run in result.runs)
    for case in cases:
        paired = [run for run in result.runs if run.case_id == case.case_id]
        assert {run.arm for run in paired} == set(config.arms)
        assert len({run.system_prompt_sha256 for run in paired}) == 1
        assert len({run.task_prompt_sha256 for run in paired}) == 1


def test_frozen_reference_result_and_ci_reproduction_are_current() -> None:
    result = json.loads(
        (REPOSITORY_ROOT / "benchmarks" / "paired" / "results" / "reference.json").read_text(
            encoding="utf-8"
        )
    )
    makefile = (REPOSITORY_ROOT / "Makefile").read_text(encoding="utf-8")
    ci = (REPOSITORY_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    assert result["split"] == "development"
    assert len(result["runs"]) == 120
    assert {run["arm"] for run in result["runs"]} == {
        "no_memory",
        "rolling_summary",
        "agent_context_engine",
    }
    assert "paired-reproduce:" in makefile
    assert "make paired-reproduce" in ci


def test_published_live_development_result_is_complete_and_hash_locked() -> None:
    results_root = REPOSITORY_ROOT / "benchmarks" / "paired" / "results"
    manifest = json.loads((results_root / "results-manifest.json").read_text(encoding="utf-8"))
    live_path = results_root / "gemini-development.json"
    capture_path = results_root / "gemini-development-capture.json"
    live = json.loads(live_path.read_text(encoding="utf-8"))

    assert file_sha256(live_path) == manifest["files"]["gemini-development.json"]["sha256"]
    assert live["complete"] is True
    assert file_sha256(capture_path) == live["source_capture_sha256"]
    assert live["scoring_version"] == "2"
    assert len(live["runs"]) == 120
    assert len({(run["case_id"], run["arm"]) for run in live["runs"]}) == 120
    assert all("context_evidence_ids" in run for run in live["runs"])
    assert {run["model"] for run in live["runs"]} == {"gemini-3.5-flash-lite"}


def test_published_live_held_out_result_is_complete_and_hash_locked() -> None:
    results_root = REPOSITORY_ROOT / "benchmarks" / "paired" / "results"
    manifest = json.loads((results_root / "results-manifest.json").read_text(encoding="utf-8"))
    result_path = results_root / "gemini-held_out.json"
    capture_path = results_root / "gemini-held_out-capture.json"
    result = json.loads(result_path.read_text(encoding="utf-8"))

    assert file_sha256(result_path) == manifest["files"]["gemini-held_out.json"]["sha256"]
    assert file_sha256(capture_path) == manifest["files"]["gemini-held_out-capture.json"]["sha256"]
    assert result["complete"] is True
    assert result["split"] == "held_out"
    assert result["expected_cases"] == 160
    assert file_sha256(capture_path) == result["source_capture_sha256"]
    assert result["scoring_version"] == "2"
    assert len(result["runs"]) == 480
    assert len({(run["case_id"], run["arm"]) for run in result["runs"]}) == 480
    assert all(
        run["total_tokens"] == run["input_tokens"] + run["output_tokens"] + run["thinking_tokens"]
        for run in result["runs"]
    )


def test_live_resume_rejects_incomplete_token_accounting() -> None:
    payload = {
        "config_sha256": "frozen",
        "runs": [{"arm": "no_memory", "case_id": "case-1"}],
        "split": "development",
    }

    try:
        _validated_checkpoint_runs(payload, config_sha256="frozen", split="development")
    except RuntimeError as error:
        assert "token accounting" in str(error)
    else:
        raise AssertionError("incomplete token accounting must fail resume")
