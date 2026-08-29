from __future__ import annotations

import json
from pathlib import Path

import pytest
from scripts.release_contract import (
    ReleaseContractError,
    expected_tag,
    validate_repository_contract,
)
from scripts.reproduction_contract import verify_reproduction_contract

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_alpha_version_maps_to_human_readable_signed_tag() -> None:
    assert expected_tag("0.4.0a1") == "v0.4.0-alpha.1"


@pytest.mark.parametrize("version", ["0.4.0.dev0", "0.4.0", "v0.4.0-alpha.1", "invalid"])
def test_non_alpha_release_versions_are_rejected(version: str) -> None:
    with pytest.raises(ReleaseContractError):
        expected_tag(version)


def test_repository_satisfies_alpha_release_contract() -> None:
    report = validate_repository_contract(REPOSITORY_ROOT)

    assert report.package_version == "0.4.0a1"
    assert report.tag == "v0.4.0-alpha.1"
    assert report.license_expression == "Apache-2.0"
    assert report.required_checks == ("Python 3.11", "Python 3.12", "Python 3.13")


def test_external_reproduction_handoff_covers_build_evaluation_and_release() -> None:
    makefile = (REPOSITORY_ROOT / "Makefile").read_text(encoding="utf-8")
    guide = (
        REPOSITORY_ROOT / "docs" / "releases" / "0.4.0-alpha.1" / "INDEPENDENT_REPRODUCTION.md"
    ).read_text(encoding="utf-8")
    checklist = (
        REPOSITORY_ROOT / "docs" / "releases" / "0.4.0-alpha.1" / "RELEASE_CHECKLIST.md"
    ).read_text(encoding="utf-8")
    live_report = (
        REPOSITORY_ROOT / "docs" / "releases" / "0.4.0-alpha.1" / "LIVE_READINESS_REPORT.md"
    ).read_text(encoding="utf-8")

    assert "external-reproduce:" in makefile
    for command in (
        "release_contract.py",
        "benchmark-reproduce",
        "evidence-reconciliation-verify",
        "paired-analysis-verify",
        "paired-promotion-verify",
        ".venv/bin/pytest",
        ".venv/bin/python -m build",
    ):
        assert command in makefile
    assert "make external-reproduce" in guide
    assert "without maintainer assistance" in guide
    assert "git verify-tag v0.4.0-alpha.1" in checklist
    assert "External reproduction" in checklist
    assert "CANARY_AUTHORIZATION.md" in checklist
    assert "post-tag authorization verifier reports `GO`" in checklist
    assert "**NO GO for live traffic.**" in live_report
    assert "Required sequence to authorize a 5% canary" in live_report
    assert "production multi-host propagation" in live_report


def test_release_runner_pins_trusted_signing_identity() -> None:
    workflow = (REPOSITORY_ROOT / ".github" / "workflows" / "release.yml").read_text(
        encoding="utf-8"
    )

    assert "RELEASE_SIGNING_PUBLIC_KEY" in workflow
    assert "RELEASE_SIGNING_FINGERPRINT" in workflow
    assert "--import-options show-only" in workflow
    assert '"$actual_fingerprint" != "$expected_fingerprint"' in workflow
    assert "gpg --batch --import" in workflow
    assert "git verify-tag" in workflow


def test_independent_reproduction_contract_binds_sealed_evidence() -> None:
    report = verify_reproduction_contract(REPOSITORY_ROOT)
    template = json.loads(
        (
            REPOSITORY_ROOT / "docs" / "releases" / "0.4.0-alpha.1" / "ATTESTATION_TEMPLATE.json"
        ).read_text(encoding="utf-8")
    )
    guide = (
        REPOSITORY_ROOT / "docs" / "releases" / "0.4.0-alpha.1" / "INDEPENDENT_REPRODUCTION.md"
    ).read_text(encoding="utf-8")

    assert report["status"] == "verified"
    assert report["passing_tests"] == 523
    assert report["successor_decision"] == "GO"
    assert report["capture_sha256"] == (
        "895878449c32061dae80e559c45e05875a033f1266d4c5fe313b7c7d6ca74472"
    )
    assert template["schema_version"] == "1"
    assert template["observed_result"]["passing_tests"] == 523
    assert template["performed_by"] == "independent_engineer"
    assert template["sealed_evidence_manifest_sha256"] == (
        "8caab089a72df631ad0f7159cd3c5f3f843e43130d667c78e9f62fb71f91590e"
    )
    assert "523 tests pass" in guide
    assert "successor evidence decision reproduces as `GO`" in guide


def test_ci_reproduces_the_cross_corpus_evidence_boundary() -> None:
    workflow = (REPOSITORY_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    assert "make evidence-reconciliation-verify" in workflow


def test_ci_executes_postgres_control_integration() -> None:
    workflow = (REPOSITORY_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    assert "postgres:16" in workflow
    assert "ACE_TEST_POSTGRES_DSN" in workflow
