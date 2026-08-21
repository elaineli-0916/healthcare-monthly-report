#!/usr/bin/env python3
"""Legacy-compatible wrapper around the unified monthly report generator.

The old script only produced a Markdown draft from digest.txt. This wrapper now
builds the canonical bundle and generates both Markdown and HTML while keeping
the historical manual-preview Markdown path for API compatibility.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from generate_monthly_report import generate_report


def main() -> None:
    parser = argparse.ArgumentParser(description="生成医疗健康月报 Markdown 和 HTML")
    parser.add_argument("--month", required=True, help="月份，YYYY-MM")
    parser.add_argument("--runtime", required=True, help="monitor-healthcare-intelligence runtime 目录")
    parser.add_argument("--supplement", default=None, help="标准化 Excel 补充数据包")
    parser.add_argument("--output", default=None, help="兼容输出 Markdown 路径")
    parser.add_argument("--output-dir", default=None, help="完整报告输出目录")
    parser.add_argument("--no-llm", action="store_true", help="禁用 LLM")
    parser.add_argument("--max-events-per-section", type=int, default=80, help=argparse.SUPPRESS)
    args = parser.parse_args()

    runtime = Path(args.runtime).expanduser().resolve()
    legacy_output = Path(args.output).expanduser().resolve() if args.output else runtime / "manual-preview" / f"{args.month}-report-draft.md"
    result = generate_report(
        month=args.month,
        runtime=runtime,
        supplement=Path(args.supplement) if args.supplement else None,
        output_dir=Path(args.output_dir) if args.output_dir else None,
        no_llm=args.no_llm,
        legacy_md_output=legacy_output,
    )
    result["legacy_md_path"] = str(legacy_output)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
