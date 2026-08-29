"""Run the non-deterministic provider smoke without executing dotenv content."""

from __future__ import annotations

import json
import os
import re
import subprocess  # nosec B404
import sys
from collections.abc import Mapping
from pathlib import Path

from benchmarks.market.reproduce import (
    REQUIRED_SYSTEMS,
    FrozenBenchmarkError,
    normalize_functional_result,
)

GEMINI_KEY = re.compile(r"^[0-9A-Za-z._-]{30,80}$")


class LiveBenchmarkError(RuntimeError):
    """Raised when the live provider benchmark cannot run safely."""


def _validate_key(value: str) -> str:
    key = value.strip()
    if GEMINI_KEY.fullmatch(key) is None:
        raise LiveBenchmarkError("GEMINI_API_KEY is missing or malformed")
    return key


def read_gemini_api_key(dotenv: Path, environment: Mapping[str, str]) -> str:
    """Read one API key as data; never source or evaluate dotenv content."""

    configured = environment.get("GEMINI_API_KEY")
    if configured:
        return _validate_key(configured)
    if not dotenv.is_file():
        raise LiveBenchmarkError(f"Gemini API key file is missing: {dotenv}")
    matches: list[str] = []
    for raw_line in dotenv.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        if name.strip() == "GEMINI_API_KEY":
            matches.append(value.strip())
    if len(matches) != 1:
        raise LiveBenchmarkError(".env must contain exactly one GEMINI_API_KEY entry")
    return _validate_key(matches[0])


def run_live(repository_root: Path) -> Path:
    key = read_gemini_api_key(repository_root / ".env", os.environ)
    output = repository_root / "benchmarks" / "market" / "scratch" / "live.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    environment = os.environ.copy()
    environment["GEMINI_API_KEY"] = key
    environment["MEM0_TELEMETRY"] = "False"
    runner = repository_root / ".Codex" / "evals" / "real_world_memory_market_benchmark.py"
    fixture = repository_root / "benchmarks" / "market" / "fixtures" / "gemini-embedding-2-768.json"
    # Process isolation uses only fixed or repository-derived values, not user input.
    completed = subprocess.run(  # nosec B603
        [
            sys.executable,
            str(runner),
            "--embedding-cache",
            str(fixture),
            "--run-mem0-extraction",
        ],
        cwd=repository_root,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        timeout=300,
    )
    if completed.returncode != 0:
        raise LiveBenchmarkError(
            f"live benchmark failed with exit {completed.returncode}: {completed.stderr[-2000:]}"
        )
    try:
        payload = json.loads(completed.stdout)
        normalize_functional_result(payload, required_systems=REQUIRED_SYSTEMS)
    except (json.JSONDecodeError, FrozenBenchmarkError) as error:
        raise LiveBenchmarkError("live benchmark returned incomplete evidence") from error
    smoke = payload.get("gemini_sdk_smoke")
    if not isinstance(smoke, dict) or not smoke.get("passed"):
        raise LiveBenchmarkError("Gemini SDK smoke did not pass")
    output.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return output


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    output = run_live(root)
    print(f"live benchmark written: {output}")


if __name__ == "__main__":
    main()
