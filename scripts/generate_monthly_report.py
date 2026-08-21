#!/usr/bin/env python3
"""Generate a traceable healthcare monthly report in Markdown (and optionally HTML)."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from monthly_report import (
    MonthlyReportError,
    build_bundle,
    build_report_model,
    create_supplement_template,
    finalize_qa,
    generate_analysis,
    new_qa,
    qa_error,
    register_monthly_report,
    render_html,
    render_markdown,
    validate_html_outputs,
    validate_markdown_outputs,
)


def write_json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")


def generate_report(
    month: str,
    runtime: Path,
    selection: Path | None = None,
    output_dir: Path | None = None,
    no_llm: bool = False,
    with_html: bool = False,
    legacy_md_output: Path | None = None,
) -> dict[str, object]:
    runtime = runtime.expanduser().resolve()
    selection = selection.expanduser().resolve() if selection else None
    selected_output = (output_dir or runtime / "reports" / month).expanduser().resolve()
    selected_output.mkdir(parents=True, exist_ok=True)
    qa = new_qa(month)
    paths = {
        "bundle": selected_output / "monthly_bundle.json",
        "model": selected_output / "report_model.json",
        "markdown": selected_output / f"healthcare_monthly_{month}.md",
        "qa": selected_output / "qa.json",
    }
    if with_html:
        paths["html"] = selected_output / f"healthcare_monthly_{month}.html"
    try:
        bundle = build_bundle(month, runtime, selection, qa)
        write_json(paths["bundle"], bundle)
        if qa["errors"]:
            finalize_qa(qa)
            write_json(paths["qa"], qa)
            raise MonthlyReportError("输入数据存在阻断错误，请查看 qa.json")

        analysis = generate_analysis(bundle, runtime, no_llm, qa)
        model = build_report_model(bundle, analysis, qa)
        markdown = render_markdown(model)
        rendered_html = render_html(model) if with_html else ""
        validate_markdown_outputs(markdown, model, qa)
        if with_html:
            validate_html_outputs(rendered_html, model, qa)
        if qa["errors"]:
            finalize_qa(qa)
            write_json(paths["qa"], qa)
            raise MonthlyReportError("报告渲染存在阻断错误，请查看 qa.json")
        finalize_qa(qa)
        model["qa_summary"] = {
            "status": qa["status"],
            "warning_count": len(qa["warnings"]),
            "error_count": len(qa["errors"]),
        }
        markdown = render_markdown(model)
        if with_html:
            rendered_html = render_html(model)

        write_json(paths["model"], model)
        paths["markdown"].write_text(markdown, encoding="utf-8")
        if with_html:
            paths["html"].write_text(rendered_html, encoding="utf-8")
        html_path = paths.get("html") or paths["markdown"]
        report_id = register_monthly_report(runtime, month, html_path, bundle["stats"], analysis, qa)
        finalize_qa(qa)
        updated_summary = {
            "status": qa["status"],
            "warning_count": len(qa["warnings"]),
            "error_count": len(qa["errors"]),
        }
        if updated_summary != model["qa_summary"]:
            model["qa_summary"] = updated_summary
            write_json(paths["model"], model)
            paths["markdown"].write_text(render_markdown(model), encoding="utf-8")
            if with_html:
                paths["html"].write_text(render_html(model), encoding="utf-8")
        write_json(paths["qa"], qa)
        if legacy_md_output:
            legacy_md_output = legacy_md_output.expanduser().resolve()
            legacy_md_output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(paths["markdown"], legacy_md_output)
        return {
            "report_id": report_id,
            "status": qa["status"],
            "output_dir": str(selected_output),
            "paths": {key: str(value) for key, value in paths.items()},
            "warnings": len(qa["warnings"]),
            "html_generated": with_html,
        }
    except Exception as exc:
        if isinstance(exc, MonthlyReportError) and not qa["errors"]:
            qa_error(qa, "generation_blocked", str(exc))
        finalize_qa(qa)
        write_json(paths["qa"], qa)
        raise


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="医疗健康行业月报生成器")
    subparsers = parser.add_subparsers(dest="command", required=True)

    template = subparsers.add_parser("template", help="生成标准化 Excel 补充数据包模板")
    template.add_argument("--output", required=True, help="输出 .xlsx 路径")
    template.add_argument("--month", default="", help="预填报告月份，YYYY-MM")

    generate = subparsers.add_parser("generate", help="生成 Markdown、QA 文件（默认不生成 HTML）")
    generate.add_argument("--month", required=True, help="报告月份，YYYY-MM")
    generate.add_argument("--runtime", required=True, help="monitor-healthcare-intelligence runtime 目录")
    generate.add_argument("--selection", default=None, help="selection.yaml 选择文件（月报事实层唯一输入）")
    generate.add_argument("--output-dir", default=None, help="输出目录，默认 <runtime>/reports/YYYY-MM")
    generate.add_argument("--no-llm", action="store_true", help="禁用 LLM，仅生成事实稿和分析占位内容")
    generate.add_argument("--with-html", action="store_true", help="同时生成自包含 A4 HTML（默认不生成）")
    generate.add_argument("--legacy-md-output", default=None, help=argparse.SUPPRESS)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "template":
            output = create_supplement_template(Path(args.output).expanduser().resolve(), args.month)
            print(json.dumps({"status": "created", "path": str(output)}, ensure_ascii=False))
            return 0
        result = generate_report(
            month=args.month,
            runtime=Path(args.runtime),
            selection=Path(args.selection) if args.selection else None,
            output_dir=Path(args.output_dir) if args.output_dir else None,
            no_llm=args.no_llm,
            with_html=args.with_html,
            legacy_md_output=Path(args.legacy_md_output) if args.legacy_md_output else None,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (MonthlyReportError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"未预期错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
