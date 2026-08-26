"""Generate or verify the fail-closed paired-evaluation promotion decision."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from benchmarks.paired.promotion import build_promotion_decision, render_promotion_report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--analysis", type=Path, required=True)
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--pricing", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    decision = build_promotion_decision(
        result_path=args.result,
        analysis_path=args.analysis,
        policy_path=args.policy,
        pricing_path=args.pricing,
    )
    content = json.dumps(decision, indent=2, sort_keys=True) + "\n"
    report = render_promotion_report(decision)
    if args.check:
        if not args.output.is_file() or args.output.read_text(encoding="utf-8") != content:
            raise SystemExit(f"promotion decision differs: {args.output}")
        if not args.report.is_file() or args.report.read_text(encoding="utf-8") != report:
            raise SystemExit(f"promotion report differs: {args.report}")
        print(f"promotion decision reproduced: {args.output}")
        return
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(content, encoding="utf-8")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(report, encoding="utf-8")
    print(f"promotion decision written: {args.output}")


if __name__ == "__main__":
    main()
