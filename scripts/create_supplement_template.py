#!/usr/bin/env python3
"""Compatibility entry point for creating the monthly supplement workbook."""

from __future__ import annotations

import argparse
from pathlib import Path

from monthly_report import create_supplement_template


def main() -> None:
    parser = argparse.ArgumentParser(description="生成医疗健康月报 Excel 补充数据包模板")
    parser.add_argument("--output", required=True, help="输出 .xlsx 路径")
    parser.add_argument("--month", default="", help="预填月份，YYYY-MM")
    args = parser.parse_args()
    path = create_supplement_template(Path(args.output).expanduser().resolve(), args.month)
    print(f"Excel 模板已生成：{path}")


if __name__ == "__main__":
    main()
