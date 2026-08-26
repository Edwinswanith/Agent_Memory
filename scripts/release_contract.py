"""Validate the repository contract for signed alpha releases."""

from __future__ import annotations

import argparse
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

ALPHA_VERSION = re.compile(r"^(?P<base>[0-9]+\.[0-9]+\.[0-9]+)a(?P<number>[1-9][0-9]*)$")
REQUIRED_CHECKS = ("Python 3.11", "Python 3.12", "Python 3.13")


class ReleaseContractError(ValueError):
    """Raised when release governance is incomplete or inconsistent."""


@dataclass(frozen=True, slots=True)
class ReleaseContractReport:
    """Validated release identity and required CI checks."""

    package_version: str
    tag: str
    license_expression: str
    required_checks: tuple[str, ...]


def expected_tag(version: str) -> str:
    """Convert a PEP 440 alpha version to the public Git tag spelling."""

    match = ALPHA_VERSION.fullmatch(version)
    if match is None:
        raise ReleaseContractError(f"expected a PEP 440 alpha version, got {version!r}")
    return f"v{match.group('base')}-alpha.{match.group('number')}"


def _read_required(root: Path, relative_path: str) -> str:
    path = root / relative_path
    if not path.is_file():
        raise ReleaseContractError(f"required release file is missing: {relative_path}")
    content = path.read_text(encoding="utf-8")
    if not content.strip():
        raise ReleaseContractError(f"required release file is empty: {relative_path}")
    return content


def _require_text(content: str, token: str, relative_path: str) -> None:
    if token not in content:
        raise ReleaseContractError(f"{relative_path} is missing required contract token: {token}")


def validate_repository_contract(root: Path) -> ReleaseContractReport:
    """Validate licensing, version identity, CI, and release-workflow controls."""

    pyproject_text = _read_required(root, "pyproject.toml")
    project = tomllib.loads(pyproject_text)["project"]
    package_version = str(project["version"])
    tag = expected_tag(package_version)
    license_expression = str(project.get("license", ""))
    if license_expression != "Apache-2.0":
        raise ReleaseContractError("pyproject.toml must declare license = 'Apache-2.0'")

    package_init = _read_required(root, "src/agent_context_engine/__init__.py")
    _require_text(package_init, f'__version__ = "{package_version}"', "package __init__")

    license_text = _read_required(root, "LICENSE")
    _require_text(license_text, "Apache License", "LICENSE")
    _require_text(license_text, "Version 2.0, January 2004", "LICENSE")
    _read_required(root, "NOTICE")
    _read_required(root, "SECURITY.md")
    _read_required(root, "CONTRIBUTING.md")
    codeowners = _read_required(root, ".github/CODEOWNERS")
    _require_text(codeowners, "* @Edwinswanith", ".github/CODEOWNERS")

    ci = _read_required(root, ".github/workflows/ci.yml")
    _require_text(ci, "workflow_call:", ".github/workflows/ci.yml")
    for python_version in ("3.11", "3.12", "3.13"):
        _require_text(ci, f'"{python_version}"', ".github/workflows/ci.yml")

    release = _read_required(root, ".github/workflows/release.yml")
    for token in (
        'tags: ["v*"]',
        "git verify-tag",
        "attestations: write",
        "id-token: write",
        "gh release create",
        "--prerelease",
        "scripts/release_contract.py",
    ):
        _require_text(release, token, ".github/workflows/release.yml")

    return ReleaseContractReport(
        package_version=package_version,
        tag=tag,
        license_expression=license_expression,
        required_checks=REQUIRED_CHECKS,
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--tag")
    args = parser.parse_args()
    report = validate_repository_contract(args.root.resolve())
    if args.tag is not None and args.tag != report.tag:
        raise SystemExit(f"release tag {args.tag!r} does not match {report.tag!r}")
    print(f"release contract valid: {report.tag}")


if __name__ == "__main__":
    main()
