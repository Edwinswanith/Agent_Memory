"""Frozen controls and adapters for the successor paired evaluation."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent_context_engine import ContextMode
from benchmarks.paired.config import PairedConfig, load_frozen_config, verify_frozen_config
from benchmarks.paired.contexts import (
    AgentContextAdapter,
    ContextAdapter,
    NoMemoryAdapter,
    RollingSummaryAdapter,
)


class SuccessorConfigViolation(ValueError):
    """Raised when successor controls or hashes drift."""


@dataclass(frozen=True, slots=True)
class SuccessorConfig:
    root: Path
    paired: PairedConfig
    context_mode: ContextMode
    runtime_may_load_scorer_oracles: bool
    sealed_final_oracle_access: str
    reference_cases_per_family: int
    adapters: dict[str, ContextAdapter]


@dataclass(frozen=True, slots=True)
class SuccessorConfigReport:
    config_sha256: str
    system_prompt_sha256: str
    task_prompt_sha256: str
    successor_sha256: str
    runtime_descriptor_sha256: str
    runtime_manifest_sha256: str
    scorer_oracle_sha256: str
    pricing_sha256: str


@dataclass(frozen=True, slots=True)
class SuccessorRuntimeConfigReport:
    """Hashes available to capture without opening scorer-only answer data."""

    config_sha256: str
    system_prompt_sha256: str
    task_prompt_sha256: str
    successor_sha256: str
    runtime_descriptor_sha256: str
    runtime_manifest_sha256: str


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _successor_root(repository_root: Path) -> Path:
    return repository_root / "benchmarks" / "successor"


def load_successor_config(repository_root: Path) -> SuccessorConfig:
    root = _successor_root(repository_root)
    paired = load_frozen_config(root)
    payload = json.loads((root / "successor.json").read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("schema_version") != "1":
        raise SuccessorConfigViolation("invalid successor configuration")
    if payload.get("context_mode") != "compact":
        raise SuccessorConfigViolation("successor memory arms must use compact context")
    runtime_access = payload.get("runtime_may_load_scorer_oracles")
    reference_cases = payload.get("reference_cases_per_family")
    oracle_access = payload.get("sealed_final_oracle_access")
    if runtime_access is not False or oracle_access != "scorer_only":
        raise SuccessorConfigViolation("successor oracle isolation changed")
    if (
        not isinstance(reference_cases, int)
        or isinstance(reference_cases, bool)
        or reference_cases < 1
    ):
        raise SuccessorConfigViolation("invalid reference case count")
    adapters: dict[str, ContextAdapter] = {
        "agent_context_engine": AgentContextAdapter(
            context_mode=ContextMode.COMPACT,
            batch_ingestion=True,
        ),
        "no_memory": NoMemoryAdapter(context_mode=ContextMode.COMPACT),
        "rolling_summary": RollingSummaryAdapter(context_mode=ContextMode.COMPACT),
    }
    return SuccessorConfig(
        root=root,
        paired=paired,
        context_mode=ContextMode.COMPACT,
        runtime_may_load_scorer_oracles=False,
        sealed_final_oracle_access=str(oracle_access),
        reference_cases_per_family=reference_cases,
        adapters=adapters,
    )


def verify_successor_runtime_config(
    repository_root: Path,
) -> SuccessorRuntimeConfigReport:
    """Verify capture inputs without reading the scorer-oracle artifact."""

    root = _successor_root(repository_root)
    frozen = verify_frozen_config(root)
    manifest_path = root / "config-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("schema_version") != "1":
        raise SuccessorConfigViolation("invalid successor config manifest")
    files: Any = manifest.get("files")
    if not isinstance(files, dict):
        raise SuccessorConfigViolation("successor config manifest has no files")
    paths = {
        "successor.json": root / "successor.json",
        "data/manifest.json": root / "data" / "manifest.json",
    }
    for name, path in paths.items():
        if files.get(name) != _sha256(path):
            raise SuccessorConfigViolation(f"successor frozen file hash mismatch: {name}")
    data_manifest = json.loads(paths["data/manifest.json"].read_text(encoding="utf-8"))
    descriptor = repository_root / "benchmarks" / "accountability" / "hardening" / "cases.jsonl"
    if data_manifest.get("descriptor_sha256") != _sha256(descriptor):
        raise SuccessorConfigViolation("successor runtime descriptor hash mismatch")
    return SuccessorRuntimeConfigReport(
        config_sha256=frozen.config_sha256,
        system_prompt_sha256=frozen.system_prompt_sha256,
        task_prompt_sha256=frozen.task_prompt_sha256,
        successor_sha256=_sha256(root / "successor.json"),
        runtime_descriptor_sha256=_sha256(descriptor),
        runtime_manifest_sha256=_sha256(paths["data/manifest.json"]),
    )


def verify_successor_config(repository_root: Path) -> SuccessorConfigReport:
    """Verify both runtime controls and scorer-only oracle integrity."""

    runtime = verify_successor_runtime_config(repository_root)
    root = _successor_root(repository_root)
    manifest = json.loads((root / "config-manifest.json").read_text(encoding="utf-8"))
    scorer_path = root / "data" / "scorer-oracles.jsonl"
    pricing_path = root / "pricing.json"
    expected = manifest.get("files", {}).get("data/scorer-oracles.jsonl")
    scorer_sha256 = _sha256(scorer_path)
    if expected != scorer_sha256:
        raise SuccessorConfigViolation(
            "successor frozen file hash mismatch: data/scorer-oracles.jsonl"
        )
    data_manifest = json.loads((root / "data" / "manifest.json").read_text(encoding="utf-8"))
    if data_manifest.get("scorer_oracle_sha256") != scorer_sha256:
        raise SuccessorConfigViolation("successor scorer oracle manifest hash mismatch")
    pricing_sha256 = _sha256(pricing_path)
    if manifest.get("files", {}).get("pricing.json") != pricing_sha256:
        raise SuccessorConfigViolation("successor frozen file hash mismatch: pricing.json")
    return SuccessorConfigReport(
        config_sha256=runtime.config_sha256,
        system_prompt_sha256=runtime.system_prompt_sha256,
        task_prompt_sha256=runtime.task_prompt_sha256,
        successor_sha256=runtime.successor_sha256,
        runtime_descriptor_sha256=runtime.runtime_descriptor_sha256,
        runtime_manifest_sha256=runtime.runtime_manifest_sha256,
        scorer_oracle_sha256=scorer_sha256,
        pricing_sha256=pricing_sha256,
    )
