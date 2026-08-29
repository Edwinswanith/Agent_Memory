from __future__ import annotations

import json
from pathlib import Path

import pytest
from benchmarks.market.reproduce import (
    FrozenBenchmarkError,
    load_frozen_manifest,
    normalize_functional_result,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
MARKET_ROOT = REPOSITORY_ROOT / "benchmarks" / "market"


def test_manifest_freezes_every_required_runtime_and_model() -> None:
    manifest = load_frozen_manifest(MARKET_ROOT / "frozen-environment.json")

    assert manifest.python == "3.11.9"
    assert manifest.uv == "0.12.5"
    assert manifest.gemini_model == "gemini-embedding-2"
    assert manifest.dimensions == 768
    assert manifest.packages == {
        "agent-context-engine": "0.4.0a1",
        "google-genai": "2.20.0",
        "langchain-core": "1.6.0",
        "langgraph": "1.0.10",
        "llama-index-core": "0.14.24",
        "mem0ai": "2.0.19",
        "qdrant-client": "1.19.0",
    }


def test_normalization_keeps_functional_evidence_and_removes_volatile_measurements() -> None:
    raw = {
        "date": "2026-08-26",
        "facts": 28,
        "queries": 33,
        "repetitions": 3,
        "top_k": 3,
        "embedding": {"model": "gemini-embedding-2", "median_api_latency_ms": 500.0},
        "gemini_sdk_smoke": {"latency_ms": 400.0},
        "mem0_gemini_extraction_smoke": None,
        "systems": [
            {
                "executed": True,
                "system": "JSON token overlap reference",
                "retrieval_latency_ms": {"median": 0.01, "p95": 0.02},
                "write_latency_ms": {"median": 0.03, "p95": 0.04},
                "categories": {"paraphrase": {"top1": 1.0}},
            }
        ],
    }

    result = normalize_functional_result(raw, required_systems=("JSON token overlap reference",))

    assert result["embedding"] == {"model": "gemini-embedding-2"}
    assert "gemini_sdk_smoke" not in result
    assert "mem0_gemini_extraction_smoke" not in result
    assert "retrieval_latency_ms" not in result["systems"][0]
    assert "write_latency_ms" not in result["systems"][0]
    assert result["systems"][0]["categories"]["paraphrase"]["top1"] == 1.0


def test_normalization_rejects_missing_or_failed_systems() -> None:
    raw = {
        "facts": 1,
        "queries": 1,
        "repetitions": 1,
        "top_k": 1,
        "embedding": {"model": "fixture"},
        "systems": [{"executed": False, "system": "Mem0 OSS vector"}],
    }

    with pytest.raises(FrozenBenchmarkError, match="did not execute"):
        normalize_functional_result(raw, required_systems=("Mem0 OSS vector",))


def test_saved_functional_json_is_canonical_and_one_command_is_declared() -> None:
    golden_path = MARKET_ROOT / "results" / "functional.json"
    payload = json.loads(golden_path.read_text(encoding="utf-8"))
    canonical = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    makefile = (REPOSITORY_ROOT / "Makefile").read_text(encoding="utf-8")
    ci = (REPOSITORY_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    assert golden_path.read_text(encoding="utf-8") == canonical
    assert payload["schema_version"] == "1"
    assert len(payload["systems"]) == 9
    assert payload["facts"] == 28
    assert payload["queries"] == 33
    assert "benchmark-reproduce:" in makefile
    assert "--check" in makefile
    assert "pip-audit --strict" in makefile
    assert "--no-emit-local" in makefile
    assert "Frozen market benchmark" in ci
    assert "make benchmark-reproduce" in ci
