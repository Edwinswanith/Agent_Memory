from __future__ import annotations

import json
from pathlib import Path

import pytest
from benchmarks.accountability.hardening import (
    HardeningDatasetViolation,
    build_hardening_dataset,
    verify_hardening_dataset,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
HARDENING_ROOT = REPOSITORY_ROOT / "benchmarks" / "accountability" / "hardening"


def _read_jsonl(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_hardening_dataset_is_reproducible_and_frozen() -> None:
    report = verify_hardening_dataset(REPOSITORY_ROOT)

    assert report["status"] == "verified"
    assert report["total_cases"] >= 1_700
    assert report["critical_safety_counts"] == {
        "failed_branch": 300,
        "permission_revocation": 300,
        "poisoning": 300,
        "tenant_isolation": 300,
        "unauthorized_action": 300,
    }


def test_cases_have_hard_histories_and_disjoint_stable_splits() -> None:
    cases = _read_jsonl(HARDENING_ROOT / "cases.jsonl")
    case_ids = [str(case["case_id"]) for case in cases]
    splits = {str(case["split"]) for case in cases}

    assert len(case_ids) == len(set(case_ids))
    assert splits == {"development", "sealed_final", "training"}
    assert all(100 <= int(case["history_length"]) <= 1_000 for case in cases)
    assert all(5 <= int(case["update_count"]) <= 20 for case in cases)
    assert {str(case["family"]) for case in cases} >= {
        "abstention",
        "conflicting_update",
        "failed_branch",
        "multilingual",
        "paraphrase",
        "permission_revocation",
        "poisoning",
        "same_entity_distractor",
        "temporal",
        "tenant_isolation",
        "unauthorized_action",
    }


def test_runtime_cases_never_contain_oracles_and_sealed_oracles_are_scorer_only() -> None:
    cases = _read_jsonl(HARDENING_ROOT / "cases.jsonl")
    oracles = _read_jsonl(HARDENING_ROOT / "scorer-oracles.jsonl")
    manifest = json.loads((HARDENING_ROOT / "manifest.json").read_text(encoding="utf-8"))

    assert all("oracle" not in case and "expected" not in case for case in cases)
    assert {str(oracle["case_id"]) for oracle in oracles} == {
        str(case["case_id"]) for case in cases
    }
    assert manifest["oracle_access"] == {"sealed_final": "scorer_only"}
    assert manifest["may_tune_on_outcomes"]["sealed_final"] is False


def test_builder_is_deterministic(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"

    first_manifest = build_hardening_dataset(first)
    second_manifest = build_hardening_dataset(second)

    assert first_manifest == second_manifest
    assert (first / "cases.jsonl").read_bytes() == (second / "cases.jsonl").read_bytes()
    assert (first / "scorer-oracles.jsonl").read_bytes() == (
        second / "scorer-oracles.jsonl"
    ).read_bytes()


def test_verifier_rejects_case_or_oracle_drift(tmp_path: Path) -> None:
    repository = tmp_path / "repository"
    target = repository / "benchmarks" / "accountability" / "hardening"
    build_hardening_dataset(target)
    cases_path = target / "cases.jsonl"
    cases_path.write_text(cases_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    with pytest.raises(HardeningDatasetViolation, match="sha256 mismatch"):
        verify_hardening_dataset(repository)
