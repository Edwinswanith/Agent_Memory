"""Scorer-only publication and verification of sealed successor evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from benchmarks.paired.statistics import load_pricing_profile
from benchmarks.successor.analysis import analyze_successor_result, render_successor_report
from benchmarks.successor.capture import capture_result_from_payload
from benchmarks.successor.config import load_successor_config, verify_successor_config
from benchmarks.successor.dataset import load_runtime_cases
from benchmarks.successor.promotion import (
    evaluate_successor_promotion,
    render_promotion_report,
)
from benchmarks.successor.scoring import load_scoring_oracles, score_capture
from benchmarks.successor.sealed_capture import (
    SealedCaptureViolation,
    verify_sealed_capture,
)


class SuccessorSealedScoreViolation(RuntimeError):
    """Raised when sealed scoring lacks an intact prior capture boundary."""


def _sha256_content(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()


def _json_content(payload: dict[str, Any]) -> str:
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _sealed_contents(
    repository_root: Path,
    *,
    results_root: Path,
    bootstrap_samples: int,
) -> dict[str, str]:
    try:
        verify_sealed_capture(repository_root, results_root=results_root)
    except (OSError, SealedCaptureViolation) as error:
        raise SuccessorSealedScoreViolation(
            "published sealed capture and pre-scoring manifest are required"
        ) from error

    config = load_successor_config(repository_root)
    frozen = verify_successor_config(repository_root)
    capture_path = results_root / "gemini-sealed-capture.json"
    capture_content = capture_path.read_text(encoding="utf-8")
    capture_payload = json.loads(capture_content)
    capture = capture_result_from_payload(capture_payload)
    cases = load_runtime_cases(repository_root, split="sealed_final")
    oracles = load_scoring_oracles(repository_root, split="sealed_final")
    scored = score_capture(capture, cases=cases, oracles=oracles)
    scored_payload = {
        **scored.to_payload(),
        "capture_sha256": _sha256_content(capture_content),
        "complete": True,
        "expected_cases": 120,
    }
    scored_content = _json_content(scored_payload)
    provider_timeouts = sum(
        run.get("provider_error") is not None for run in capture_payload["runs"]
    )
    latency_failures = sum(bool(run["latency_limit_exceeded"]) for run in capture_payload["runs"])
    task_block_attempts = int(capture_payload.get("task_block_attempts", 120))
    run_metadata = {
        "completed_task_blocks": 120,
        "discarded_task_block_attempts": max(task_block_attempts - 120, 0),
        "latency_failure_runs_in_published_capture": latency_failures,
        "partial_task_blocks_published": 0,
        "provider_timeout_runs_in_published_capture": provider_timeouts,
        "published_capture_sha256": _sha256_content(capture_content),
        "schema_version": "1",
        "scoring_started_after_capture": True,
        "task_block_attempts": task_block_attempts,
    }
    analysis = analyze_successor_result(
        scored_payload,
        pricing=load_pricing_profile(config.root / "pricing.json"),
        bootstrap_samples=bootstrap_samples,
    )
    analysis["run_metadata"] = run_metadata
    analysis_content = _json_content(analysis)
    report_content = render_successor_report(
        analysis,
        title="Successor sealed-final evaluation",
    )
    policy_path = repository_root / "benchmarks" / "accountability" / "promotion-policy-v2.json"
    safety_path = (
        repository_root / "benchmarks" / "accountability" / "hardening" / "policy-results.json"
    )
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    safety = json.loads(safety_path.read_text(encoding="utf-8"))
    decision = evaluate_successor_promotion(analysis, policy=policy, safety=safety)
    decision.update(
        {
            "capture_sha256": _sha256_content(capture_content),
            "policy_sha256": hashlib.sha256(policy_path.read_bytes()).hexdigest(),
            "safety_evidence_sha256": hashlib.sha256(safety_path.read_bytes()).hexdigest(),
            "scorer_oracle_sha256": frozen.scorer_oracle_sha256,
        }
    )
    decision_content = _json_content(decision)
    promotion_report_content = render_promotion_report(decision)
    metadata_content = _json_content(run_metadata)
    contents = {
        "../analysis/SEALED_REPORT.md": report_content,
        "../analysis/sealed.json": analysis_content,
        "../promotion/CANARY_DECISION.md": promotion_report_content,
        "../promotion/decision.json": decision_content,
        "../sealed-run-metadata.json": metadata_content,
        "gemini-sealed-scored.json": scored_content,
    }
    evidence_manifest = {
        "capture_boundary": {
            "capture_sha256": _sha256_content(capture_content),
            "published_before_scoring": True,
            "scorer_oracles_loaded_by_capture": False,
        },
        "files": {name: _sha256_content(content) for name, content in contents.items()},
        "schema_version": "1",
        "status": "sealed_scored",
    }
    contents["sealed-evidence-manifest.json"] = _json_content(evidence_manifest)
    return contents


def _output_paths(
    *,
    successor_root: Path,
    results_root: Path,
    analysis_root: Path,
    promotion_root: Path,
) -> dict[str, Path]:
    return {
        "../analysis/SEALED_REPORT.md": analysis_root / "SEALED_REPORT.md",
        "../analysis/sealed.json": analysis_root / "sealed.json",
        "../promotion/CANARY_DECISION.md": promotion_root / "CANARY_DECISION.md",
        "../promotion/decision.json": promotion_root / "decision.json",
        "../sealed-run-metadata.json": successor_root / "sealed-run-metadata.json",
        "gemini-sealed-scored.json": results_root / "gemini-sealed-scored.json",
        "sealed-evidence-manifest.json": results_root / "sealed-evidence-manifest.json",
    }


def publish_sealed_score(
    repository_root: Path,
    *,
    results_root: Path | None = None,
    analysis_root: Path | None = None,
    promotion_root: Path | None = None,
    bootstrap_samples: int = 10_000,
) -> dict[str, int | str]:
    config = load_successor_config(repository_root)
    results_root = results_root or config.root / "results"
    analysis_root = analysis_root or config.root / "analysis"
    promotion_root = promotion_root or config.root / "promotion"
    contents = _sealed_contents(
        repository_root,
        results_root=results_root,
        bootstrap_samples=bootstrap_samples,
    )
    paths = _output_paths(
        successor_root=config.root,
        results_root=results_root,
        analysis_root=analysis_root,
        promotion_root=promotion_root,
    )
    for path in paths.values():
        path.parent.mkdir(parents=True, exist_ok=True)
    for name, content in contents.items():
        path = paths[name]
        if path.exists() and path.read_text(encoding="utf-8") != content:
            raise SuccessorSealedScoreViolation(
                f"refusing to overwrite sealed scored evidence: {path.name}"
            )
        path.write_text(content, encoding="utf-8")
    return {"cases": 120, "runs": 360, "status": "published"}


def verify_sealed_score(
    repository_root: Path,
    *,
    bootstrap_samples: int = 10_000,
) -> dict[str, int | str]:
    config = load_successor_config(repository_root)
    results_root = config.root / "results"
    analysis_root = config.root / "analysis"
    promotion_root = config.root / "promotion"
    contents = _sealed_contents(
        repository_root,
        results_root=results_root,
        bootstrap_samples=bootstrap_samples,
    )
    paths = _output_paths(
        successor_root=config.root,
        results_root=results_root,
        analysis_root=analysis_root,
        promotion_root=promotion_root,
    )
    for name, expected in contents.items():
        path = paths[name]
        if not path.is_file() or path.read_text(encoding="utf-8") != expected:
            raise SuccessorSealedScoreViolation(f"sealed scored evidence differs: {path.name}")
    return {"cases": 120, "runs": 360, "status": "verified"}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    report = verify_sealed_score(root) if args.check else publish_sealed_score(root)
    print(
        f"successor sealed scoring: cases={report['cases']} "
        f"runs={report['runs']} status={report['status']}"
    )


if __name__ == "__main__":
    main()
