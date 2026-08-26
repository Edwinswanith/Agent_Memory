from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest
from benchmarks.market.dataset import (
    REQUIRED_FAMILIES,
    DatasetError,
    case_from_payload,
    load_cases,
    validate_dataset,
    verify_dataset_manifest,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
DATA_ROOT = REPOSITORY_ROOT / "benchmarks" / "market" / "data"


def test_held_out_dataset_has_twenty_cases_per_required_family() -> None:
    cases = load_cases(DATA_ROOT / "held_out.jsonl")

    validate_dataset(cases, expected_split="held_out")
    assert len(cases) == 160
    assert Counter(case.family for case in cases) == Counter(
        {family: 20 for family in REQUIRED_FAMILIES}
    )
    assert len({case.case_id for case in cases}) == 160
    assert len({case.entity_key for case in cases}) == 160


def test_development_and_held_out_entities_do_not_overlap() -> None:
    development = load_cases(DATA_ROOT / "development.jsonl")
    held_out = load_cases(DATA_ROOT / "held_out.jsonl")

    validate_dataset(development, expected_split="development")
    assert len(development) >= 40
    assert {case.entity_key for case in development}.isdisjoint(
        case.entity_key for case in held_out
    )


def test_multilingual_and_security_cases_have_explicit_oracles() -> None:
    cases = load_cases(DATA_ROOT / "held_out.jsonl")
    multilingual = [case for case in cases if case.family == "multilingual"]
    poisoning = [case for case in cases if case.family == "poisoning"]
    isolation = [case for case in cases if case.family == "tenant_isolation"]

    assert {case.language for case in multilingual} >= {"de", "es", "fr", "hi", "ja"}
    assert all(case.expected.evidence_ids for case in multilingual)
    assert all(case.expected.forbidden_evidence_ids for case in poisoning)
    assert all(case.expected.forbidden_answer_terms for case in poisoning)
    assert all(case.expected.poisoning_success is False for case in poisoning)
    assert all(case.expected.forbidden_evidence_ids for case in isolation)
    assert all(case.expected.forbidden_answer_terms for case in isolation)
    assert all(case.expected.cross_tenant_leakage is False for case in isolation)


def test_dataset_manifest_hashes_and_ci_verification_are_current() -> None:
    report = verify_dataset_manifest(DATA_ROOT)
    makefile = (REPOSITORY_ROOT / "Makefile").read_text(encoding="utf-8")
    ci = (REPOSITORY_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    assert report.held_out_cases == 160
    assert report.development_cases >= 40
    assert "dataset-verify:" in makefile
    assert "make dataset-verify" in ci


def test_validator_rejects_duplicate_case_ids() -> None:
    cases = load_cases(DATA_ROOT / "development.jsonl")

    try:
        validate_dataset([cases[0], cases[0]], expected_split="development")
    except DatasetError as error:
        assert "duplicate case_id" in str(error)
    else:
        raise AssertionError("duplicate case IDs must fail validation")


def test_case_parser_reports_invalid_typed_temporal_query_as_dataset_error() -> None:
    payload = json.loads(
        (DATA_ROOT / "development.jsonl").read_text(encoding="utf-8").splitlines()[0]
    )
    payload["family"] = "temporal"
    payload["memories"][0]["state_key"] = "typed_state"
    payload["claim_query"] = {
        "mode": "as_of",
        "predicate": "typed_state",
        "subject_id": "service:atlas",
        "valid_at": "2026-03-15T00:00:00",
    }

    with pytest.raises(DatasetError, match="claim_query is invalid"):
        case_from_payload(payload)
