"""Run and verify the deterministic functional market benchmark."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess  # nosec B404
import sys
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

REQUIRED_SYSTEMS = (
    "JSON token overlap reference",
    "Dense cosine reference",
    "Agent Context Engine lexical",
    "Agent Context Engine hybrid RRF",
    "LangGraph InMemoryStore",
    "LangChain InMemoryVectorStore",
    "Qdrant Client local",
    "LlamaIndex SimpleVectorStore",
    "Mem0 OSS vector",
)
VOLATILE_TOP_LEVEL = {
    "architecture_only_not_executed",
    "date",
    "gemini_sdk_smoke",
    "mem0_gemini_extraction_smoke",
}
VOLATILE_SYSTEM_FIELDS = {"retrieval_latency_ms", "write_latency_ms"}


class FrozenBenchmarkError(RuntimeError):
    """Raised when the frozen benchmark contract cannot be reproduced."""


@dataclass(frozen=True, slots=True)
class FrozenManifest:
    python: str
    uv: str
    gemini_model: str
    dimensions: int
    packages: dict[str, str]
    embedding_fixture: str
    embedding_fixture_sha256: str


def canonical_json(payload: object) -> str:
    """Serialize benchmark evidence with stable ordering and whitespace."""

    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def source_tree_sha256(root: Path) -> str:
    """Hash production source paths and bytes independently of Git metadata."""

    digest = hashlib.sha256()
    source_root = root / "src" / "agent_context_engine"
    paths = sorted(path for path in source_root.rglob("*.py") if path.is_file())
    if not paths:
        raise FrozenBenchmarkError("production source tree is empty")
    for path in paths:
        relative = path.relative_to(root).as_posix().encode()
        digest.update(len(relative).to_bytes(4, "big"))
        digest.update(relative)
        content = path.read_bytes()
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def load_frozen_manifest(path: Path) -> FrozenManifest:
    payload = json.loads(path.read_text(encoding="utf-8"))
    try:
        return FrozenManifest(
            python=str(payload["python"]),
            uv=str(payload["uv"]),
            gemini_model=str(payload["gemini_model"]),
            dimensions=int(payload["dimensions"]),
            packages={str(key): str(value) for key, value in payload["packages"].items()},
            embedding_fixture=str(payload["embedding_fixture"]),
            embedding_fixture_sha256=str(payload["embedding_fixture_sha256"]),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise FrozenBenchmarkError("invalid frozen environment manifest") from error


def validate_runtime(manifest: FrozenManifest) -> None:
    actual_python = ".".join(str(part) for part in sys.version_info[:3])
    if actual_python != manifest.python:
        raise FrozenBenchmarkError(
            f"Python mismatch: expected {manifest.python}, found {actual_python}"
        )
    mismatches: list[str] = []
    for package, expected in manifest.packages.items():
        try:
            actual = version(package)
        except PackageNotFoundError:
            actual = "not-installed"
        if actual != expected:
            mismatches.append(f"{package} expected {expected}, found {actual}")
    if mismatches:
        raise FrozenBenchmarkError("package mismatch: " + "; ".join(mismatches))


def validate_fixture(market_root: Path, manifest: FrozenManifest) -> Path:
    fixture = market_root / manifest.embedding_fixture
    if not fixture.is_file():
        raise FrozenBenchmarkError(f"embedding fixture is missing: {fixture}")
    actual = file_sha256(fixture)
    if actual != manifest.embedding_fixture_sha256:
        raise FrozenBenchmarkError(
            f"embedding fixture hash mismatch: expected {manifest.embedding_fixture_sha256}, "
            f"found {actual}"
        )
    return fixture


def normalize_functional_result(
    raw: dict[str, Any], *, required_systems: tuple[str, ...] = REQUIRED_SYSTEMS
) -> dict[str, Any]:
    """Remove volatile measurements and reject incomplete system execution."""

    systems = raw.get("systems")
    if not isinstance(systems, list):
        raise FrozenBenchmarkError("raw benchmark has no systems list")
    by_name: dict[str, dict[str, Any]] = {}
    for row in systems:
        if not isinstance(row, dict):
            raise FrozenBenchmarkError("raw benchmark contains an invalid system row")
        name = str(row.get("system", row.get("requested", "")))
        if not row.get("executed"):
            raise FrozenBenchmarkError(f"required system did not execute: {name or 'unknown'}")
        if name in by_name:
            raise FrozenBenchmarkError(f"duplicate system result: {name}")
        by_name[name] = row
    missing = [name for name in required_systems if name not in by_name]
    if missing:
        raise FrozenBenchmarkError(f"missing required systems: {', '.join(missing)}")

    normalized = {
        key: value for key, value in raw.items() if key not in VOLATILE_TOP_LEVEL | {"systems"}
    }
    embedding = normalized.get("embedding")
    if isinstance(embedding, dict):
        normalized["embedding"] = {
            key: value
            for key, value in embedding.items()
            if key not in {"api_calls", "cache_reused", "median_api_latency_ms"}
        }
    normalized["systems"] = [
        {key: value for key, value in by_name[name].items() if key not in VOLATILE_SYSTEM_FIELDS}
        for name in required_systems
    ]
    return normalized


def run_raw_benchmark(repository_root: Path, fixture: Path) -> dict[str, Any]:
    runner = repository_root / ".Codex" / "evals" / "real_world_memory_market_benchmark.py"
    environment = os.environ.copy()
    environment["GEMINI_API_KEY"] = "frozen-replay-does-not-call-provider"
    environment["MEM0_TELEMETRY"] = "False"
    command = [
        sys.executable,
        str(runner),
        "--embedding-cache",
        str(fixture),
        "--skip-sdk-smoke",
    ]
    # Process isolation uses only fixed or repository-derived values, not user input.
    completed = subprocess.run(  # nosec B603
        command,
        cwd=repository_root,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        timeout=180,
    )
    if completed.returncode != 0:
        raise FrozenBenchmarkError(
            f"benchmark runner failed with exit {completed.returncode}: {completed.stderr[-2000:]}"
        )
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise FrozenBenchmarkError("benchmark runner did not return JSON") from error
    if not isinstance(payload, dict):
        raise FrozenBenchmarkError("benchmark runner returned a non-object payload")
    return payload


def reproduce(repository_root: Path) -> str:
    market_root = repository_root / "benchmarks" / "market"
    manifest = load_frozen_manifest(market_root / "frozen-environment.json")
    validate_runtime(manifest)
    fixture = validate_fixture(market_root, manifest)
    raw = run_raw_benchmark(repository_root, fixture)
    functional = normalize_functional_result(raw)
    functional["frozen_environment"] = {
        "dimensions": manifest.dimensions,
        "embedding_fixture_sha256": manifest.embedding_fixture_sha256,
        "gemini_model": manifest.gemini_model,
        "packages": manifest.packages,
        "python": manifest.python,
        "source_tree_sha256": source_tree_sha256(repository_root),
        "uv": manifest.uv,
    }
    functional["schema_version"] = "1"
    return canonical_json(functional)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    repository_root = Path(__file__).resolve().parents[2]
    generated = reproduce(repository_root)
    golden = repository_root / "benchmarks" / "market" / "results" / "functional.json"
    if args.check:
        expected = golden.read_text(encoding="utf-8")
        if generated != expected:
            raise SystemExit("functional benchmark differs from the frozen result")
        print(f"functional benchmark reproduced: {file_sha256(golden)}")
        return
    output = args.output or golden
    output.write_text(generated, encoding="utf-8")
    print(f"functional benchmark written: {output}")


if __name__ == "__main__":
    main()
