from __future__ import annotations

from pathlib import Path

import pytest
from scripts.release_contract import (
    ReleaseContractError,
    expected_tag,
    validate_repository_contract,
)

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
