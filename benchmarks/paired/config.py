"""Frozen equal-control configuration for paired evaluation."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class PairedConfigError(ValueError):
    """Raised when the frozen paired-evaluation contract drifts."""


@dataclass(frozen=True, slots=True)
class PairedConfig:
    root: Path
    schema_version: str
    arms: tuple[str, ...]
    provider: str
    model: str
    model_seed: int
    temperature: float
    retry_attempts: int
    max_output_tokens: int
    memory_context_token_ceiling: int
    minimum_inter_call_ms: int
    latency_limit_ms: int
    tools: tuple[str, ...]
    toolset_id: str
    ordering_seed: str
    system_prompt: str
    task_prompt: str


@dataclass(frozen=True, slots=True)
class FrozenConfigReport:
    config_sha256: str
    system_prompt_sha256: str
    task_prompt_sha256: str


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _string(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise PairedConfigError(f"{key} must be a non-empty string")
    return value


def _positive_integer(payload: dict[str, Any], key: str) -> int:
    value = payload.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise PairedConfigError(f"{key} must be a positive integer")
    return value


def load_frozen_config(root: Path) -> PairedConfig:
    payload = json.loads((root / "config.json").read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise PairedConfigError("config must be an object")
    arms = payload.get("arms")
    tools = payload.get("tools")
    temperature = payload.get("temperature")
    if not isinstance(arms, list) or any(not isinstance(arm, str) for arm in arms):
        raise PairedConfigError("arms must be a list of strings")
    if tuple(arms) != ("no_memory", "rolling_summary", "agent_context_engine"):
        raise PairedConfigError("the three pre-registered arms changed")
    if not isinstance(tools, list) or any(not isinstance(tool, str) for tool in tools):
        raise PairedConfigError("tools must be a list of strings")
    if not isinstance(temperature, int | float) or isinstance(temperature, bool):
        raise PairedConfigError("temperature must be numeric")
    config = PairedConfig(
        root=root,
        schema_version=_string(payload, "schema_version"),
        arms=tuple(arms),
        provider=_string(payload, "provider"),
        model=_string(payload, "model"),
        model_seed=_positive_integer(payload, "model_seed"),
        temperature=float(temperature),
        retry_attempts=_positive_integer(payload, "retry_attempts"),
        max_output_tokens=_positive_integer(payload, "max_output_tokens"),
        memory_context_token_ceiling=_positive_integer(payload, "memory_context_token_ceiling"),
        minimum_inter_call_ms=_positive_integer(payload, "minimum_inter_call_ms"),
        latency_limit_ms=_positive_integer(payload, "latency_limit_ms"),
        tools=tuple(tools),
        toolset_id=_string(payload, "toolset_id"),
        ordering_seed=_string(payload, "ordering_seed"),
        system_prompt=_string(payload, "system_prompt"),
        task_prompt=_string(payload, "task_prompt"),
    )
    if config.schema_version != "1":
        raise PairedConfigError("unsupported config schema")
    if config.temperature != 0.0:
        raise PairedConfigError("held-out evaluation requires temperature zero")
    for prompt in (config.system_prompt, config.task_prompt):
        if Path(prompt).name != prompt or not (root / prompt).is_file():
            raise PairedConfigError(f"invalid prompt path: {prompt}")
    return config


def verify_frozen_config(root: Path) -> FrozenConfigReport:
    config = load_frozen_config(root)
    manifest = json.loads((root / "config-manifest.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("schema_version") != "1":
        raise PairedConfigError("invalid config manifest")
    files = manifest.get("files")
    if not isinstance(files, dict):
        raise PairedConfigError("config manifest has no files")
    paths = {
        "config.json": root / "config.json",
        config.system_prompt: root / config.system_prompt,
        config.task_prompt: root / config.task_prompt,
    }
    hashes: dict[str, str] = {}
    for name, path in paths.items():
        expected = files.get(name)
        actual = file_sha256(path)
        if expected != actual:
            raise PairedConfigError(f"frozen file hash mismatch: {name}")
        hashes[name] = actual
    return FrozenConfigReport(
        config_sha256=hashes["config.json"],
        system_prompt_sha256=hashes[config.system_prompt],
        task_prompt_sha256=hashes[config.task_prompt],
    )
