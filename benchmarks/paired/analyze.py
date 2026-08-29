"""Generate or verify machine-readable paired-evaluation analysis."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from benchmarks.paired.report import render_markdown_report
from benchmarks.paired.statistics import analyze_paired_result, load_pricing_profile


def analysis_content(input_path: Path, pricing_path: Path, *, samples: int) -> str:
    payload = json.loads(input_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("paired result must be an object")
    pricing = load_pricing_profile(pricing_path)
    analysis = analyze_paired_result(payload, pricing=pricing, bootstrap_samples=samples)
    return json.dumps(analysis, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=10_000)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--title", default="Paired evaluation report")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    content = analysis_content(args.input, root / "pricing.json", samples=args.samples)
    report_content = render_markdown_report(json.loads(content), title=args.title)
    if args.check:
        if not args.output.is_file() or args.output.read_text(encoding="utf-8") != content:
            raise SystemExit(f"paired analysis differs: {args.output}")
        if args.report is not None and (
            not args.report.is_file() or args.report.read_text(encoding="utf-8") != report_content
        ):
            raise SystemExit(f"paired report differs: {args.report}")
        print(f"paired analysis reproduced: {args.output}")
        return
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(content, encoding="utf-8")
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(report_content, encoding="utf-8")
    print(f"paired analysis written: {args.output}")


if __name__ == "__main__":
    main()
