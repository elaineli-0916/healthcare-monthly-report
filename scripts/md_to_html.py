#!/usr/bin/env python3
"""Re-render monthly HTML from report_model.json.

Markdown is no longer parsed as a data source. Both formats must be rendered
from the same report model to preserve tables, statistics, and provenance.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from monthly_report import render_html


def main() -> None:
    parser = argparse.ArgumentParser(description="从 report_model.json 重渲染自包含 HTML")
    parser.add_argument("--model", default=None, help="report_model.json 路径")
    parser.add_argument("--md", default=None, help="兼容参数；仅用于定位同目录 report_model.json")
    parser.add_argument("--output", default=None, help="输出 HTML 路径")
    parser.add_argument("--month", default=None, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if not args.model and not args.md:
        parser.error("必须提供 --model；或提供同目录含 report_model.json 的 --md")
    model_path = Path(args.model).expanduser().resolve() if args.model else Path(args.md).expanduser().resolve().parent / "report_model.json"
    if not model_path.is_file():
        print(
            f"错误：找不到报告模型 {model_path}。请先运行 generate_monthly_report.py generate，不能再从 Markdown 反向推断事实。",
            file=sys.stderr,
        )
        raise SystemExit(2)
    model = json.loads(model_path.read_text(encoding="utf-8"))
    output = Path(args.output).expanduser().resolve() if args.output else model_path.parent / f"healthcare_monthly_{model['report_month']}.html"
    output.write_text(render_html(model), encoding="utf-8")
    print(f"HTML 已生成：{output}")


if __name__ == "__main__":
    main()
