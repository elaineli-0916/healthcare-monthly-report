#!/usr/bin/env python3
"""Tests for the healthcare monthly report pipeline."""

from __future__ import annotations

import json
import hashlib
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from generate_monthly_report import generate_report
from monthly_report import (
    DOCX_RUNTIME_PATH,
    DOCX_RUNTIME_SHA256,
    HTML_BODY_RECORD_LIMITS,
    HTML_TEMPLATE_FACT_TABLE_COUNT,
    HTML_TEMPLATE_PAGE_COUNT,
    HTML_TEMPLATE_PATH,
    HTML_TEMPLATE_SHA256,
    REPORT_EXPORT_RUNTIME_ANCHOR,
    REPORT_EXPORT_RUNTIME_PATH,
    REPORT_EXPORT_RUNTIME_SHA256,
    TEMPLATE_PREVIEW_RUNTIME_BLOCK,
    MonthlyReportError,
    SHEET_SCHEMAS,
    apply_deal_corrections,
    assert_model_publication_gate,
    create_supplement_template,
    dedupe_records,
    extract_amount,
    new_qa,
    render_html,
    split_body_records,
    validate_html_template_contract,
    validate_rendered_html_contract,
)


MONTH = "2026-08"


def append_row(worksheet, values: dict[str, object]) -> None:
    headers = [cell.value for cell in worksheet[1]]
    worksheet.append([values.get(header, "") for header in headers])


def create_runtime(root: Path) -> Path:
    runtime = root / "runtime"
    db_path = runtime / "intelligence" / "healthcare_intelligence.sqlite3"
    db_path.parent.mkdir(parents=True)
    connection = sqlite3.connect(db_path)
    connection.executescript(
        """
        CREATE TABLE articles (
            id TEXT PRIMARY KEY, canonical_url TEXT NOT NULL, title TEXT NOT NULL,
            summary TEXT NOT NULL, source_name TEXT NOT NULL, source_rating TEXT NOT NULL,
            source_type TEXT NOT NULL, published_at TEXT NOT NULL, collected_at TEXT NOT NULL,
            level_1_category TEXT NOT NULL, level_2_category TEXT NOT NULL,
            classification_method TEXT NOT NULL, classification_confidence REAL NOT NULL,
            raw_json TEXT NOT NULL, first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL
        );
        CREATE TABLE events (
            id TEXT PRIMARY KEY, event_family TEXT NOT NULL, event_type TEXT NOT NULL,
            title TEXT NOT NULL, event_date TEXT NOT NULL, amount_text TEXT,
            financing_round TEXT, regulator TEXT, decision TEXT, clinical_phase TEXT,
            clinical_outcome TEXT, source_type TEXT NOT NULL DEFAULT 'auto',
            product_name TEXT, indication TEXT, approval_type TEXT, trial_id TEXT,
            trial_phase_detail TEXT, data_highlight TEXT, review_status TEXT,
            impact_direction TEXT NOT NULL, impact_horizon TEXT NOT NULL,
            confidence REAL NOT NULL, details_json TEXT NOT NULL,
            first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL
        );
        CREATE TABLE event_sources (
            event_id TEXT NOT NULL, article_id TEXT NOT NULL,
            evidence_status TEXT NOT NULL, source_rating TEXT NOT NULL,
            PRIMARY KEY(event_id, article_id)
        );
        CREATE TABLE report_runs (
            run_id TEXT PRIMARY KEY, report_date TEXT NOT NULL UNIQUE, status TEXT NOT NULL,
            coverage REAL NOT NULL, article_count INTEGER NOT NULL, event_count INTEGER NOT NULL,
            signal_count INTEGER NOT NULL, report_path TEXT NOT NULL, failures_json TEXT NOT NULL,
            started_at TEXT NOT NULL, completed_at TEXT NOT NULL
        );
        """
    )
    raw_json = json.dumps({"event_type": "投融资", "company_name": "示例生物"}, ensure_ascii=False)
    connection.execute(
        "INSERT INTO articles VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "art_1", "https://example.com/deal", "示例生物完成A轮融资", "用于推进创新药管线",
            "公司公告", "A", "company", "2026-08-05T09:00:00", "2026-08-05T10:00:00",
            "1. 创新药", "1.1 小分子创新药", "rule", 0.95, raw_json,
            "2026-08-05T10:00:00", "2026-08-05T10:00:00",
        ),
    )
    connection.execute(
        "INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "evt_deal_1", "financing", "投融资", "示例生物完成A轮融资", "2026-08-05",
            "未披露", "A轮", None, None, None, None, "auto", None, None, None, None, None,
            None, "approved", "正面", "中期", 0.9,
            json.dumps({"company_name": "示例生物"}, ensure_ascii=False),
            "2026-08-05", "2026-08-05",
        ),
    )
    connection.execute("INSERT INTO event_sources VALUES (?,?,?,?)", ("evt_deal_1", "art_1", "primary", "A"))
    for day in range(1, 21):
        date = f"2026-08-{day:02d}"
        connection.execute(
            "INSERT INTO report_runs VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (f"run_{day}", date, "success", 1.0, 1, 1, 1, "report.md", "[]", date, date),
        )
    connection.commit()
    connection.close()
    return runtime


def create_selection(path: Path, *, corrupt_regulatory: bool = False) -> Path:
    selection = {
        "month": MONTH,
        "selected": [
            {
                "event_id": "evt_deal_1",
                "company": "示例生物",
                "deal_type": "投融资",
                "amount_text": "2亿元人民币",
                "amount_value_mn": 200,
                "currency": "CNY",
                "investors": "示例资本",
                "source_rating": "A",
                "evidence_status": "primary",
            },
            {
                "record_type": "regulatory",
                "event_date": "2026-08-10",
                "company": "示例药业",
                "product_name": "药物A",
                "indication": "适应症A",
                "regulator": "NMPA",
                "region": "中国",
                "application_type": "NDA",
                "decision": "获批",
                "title": "药物A获批",
                "source_name": "NMPA",
                "source_url": "https://www.nmpa.gov.cn/example",
                "source_rating": "A",
                "evidence_status": "unverified" if corrupt_regulatory else "primary",
            },
            {
                "record_type": "clinical",
                "event_date": "2026-08-12",
                "company": "示例药业",
                "sponsor": "示例药业",
                "product_name": "药物B",
                "trial_id": "NCT00000001",
                "clinical_phase": "III期",
                "recruitment_status": "招募中",
                "title": "药物B III期试验更新",
                "source_name": "ClinicalTrials.gov",
                "source_url": "https://clinicaltrials.gov/study/NCT00000001",
                "source_rating": "A",
                "evidence_status": "primary",
            },
            {
                "record_type": "capital_market",
                "event_date": "2026-08-20",
                "company": "示例医疗",
                "ticker": "000001",
                "market": "A股",
                "event_type": "再融资",
                "progress": "董事会预案",
                "monthly_return_pct": 3.2,
                "title": "示例医疗披露再融资预案",
                "source_name": "交易所公告",
                "source_url": "https://example.com/exchange",
                "source_rating": "A",
                "evidence_status": "primary",
            },
            {
                "record_type": "policy",
                "event_date": "2026-08-15",
                "issuer": "国家医保局",
                "title": "示例支付政策",
                "scope": "创新药支付",
                "impact_summary": "明确支付边界",
                "source_name": "国家医保局",
                "source_url": "https://www.nhsa.gov.cn/example",
                "source_rating": "A",
                "evidence_status": "primary",
            },
            {
                "record_type": "calendar",
                "expected_date": "2026-09-08",
                "event_type": "临床数据",
                "company": "示例药业",
                "asset": "药物B",
                "catalyst": "学术会议数据披露",
                "title": "药物B数据披露",
                "source_name": "会议官网",
                "source_url": "https://example.com/conference",
                "source_rating": "A",
                "evidence_status": "primary",
            },
        ],
    }
    path.write_text(yaml.safe_dump(selection, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


class MonthlyReportTests(unittest.TestCase):
    def test_amount_parser(self):
        self.assertEqual(extract_amount("2亿元人民币"), (200.0, "CNY"))
        self.assertEqual(extract_amount("$15 million"), (15.0, "USD"))
        self.assertEqual(extract_amount("未披露"), (None, ""))

    def test_template_has_all_sheets_and_headers(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "supplement.xlsx"
            create_supplement_template(path, MONTH)
            workbook = load_workbook(path, read_only=True)
            self.assertEqual(set(workbook.sheetnames), set(SHEET_SCHEMAS))
            for sheet_name, columns in SHEET_SCHEMAS.items():
                headers = [cell.value for cell in next(workbook[sheet_name].iter_rows(min_row=1, max_row=1))]
                self.assertEqual(headers, columns)

    def test_html_template_contract_is_strict(self):
        template = HTML_TEMPLATE_PATH.read_text(encoding="utf-8")
        validate_html_template_contract(template)
        self.assertEqual(hashlib.sha256(template.encode("utf-8")).hexdigest(), HTML_TEMPLATE_SHA256)
        self.assertEqual(template.count('<section class="page">'), HTML_TEMPLATE_PAGE_COUNT)
        self.assertNotIn("{{", template)
        tables = re.findall(r'<table class="report-table">(.*?)</table>', template, re.DOTALL)
        self.assertEqual(len(tables), 14)
        for table in tables[:HTML_TEMPLATE_FACT_TABLE_COUNT]:
            headers = re.findall(r"<th>(.*?)</th>", table, re.DOTALL)
            self.assertEqual(headers[:2], ["序号", "日期"])
        self.assertNotIn("<th>日期</th>", tables[-1])
        toolbar = re.search(r'<div class="toolbar".*?</div>', template, re.DOTALL)
        self.assertIsNotNone(toolbar)
        self.assertEqual(
            re.findall(r'<button\b[^>]*data-action="([^"]+)"[^>]*>(.*?)</button>', toolbar.group(0), re.DOTALL),
            [
                ("toggle-edit", "在线修改"),
                ("export-markdown", "导出 Markdown"),
                ("export-word", "导出 Word"),
                ("export-pdf", "导出 PDF"),
            ],
        )
        self.assertEqual(template.count(REPORT_EXPORT_RUNTIME_ANCHOR), 1)
        self.assertEqual(template.count(TEMPLATE_PREVIEW_RUNTIME_BLOCK), 1)
        self.assertLess(
            template.index('data-template-preview-runtime="docx"'),
            template.index('data-template-preview-runtime="report-export"'),
        )
        self.assertIn(".page-edit-controls", template)
        self.assertIn('[data-editor-ui] { display:none !important; }', template)
        with self.assertRaisesRegex(MonthlyReportError, "哈希不一致"):
            validate_html_template_contract(template.replace("--eb-red: #c83f20", "--eb-red: #000000", 1))

    def test_offline_export_runtimes_are_pinned(self):
        self.assertEqual(hashlib.sha256(DOCX_RUNTIME_PATH.read_bytes()).hexdigest(), DOCX_RUNTIME_SHA256)
        self.assertEqual(
            hashlib.sha256(REPORT_EXPORT_RUNTIME_PATH.read_bytes()).hexdigest(),
            REPORT_EXPORT_RUNTIME_SHA256,
        )
        docx_runtime = DOCX_RUNTIME_PATH.read_text(encoding="utf-8")
        export_runtime = REPORT_EXPORT_RUNTIME_PATH.read_text(encoding="utf-8")
        self.assertIn("var docx =", docx_runtime)
        self.assertIn("function exportMarkdown()", export_runtime)
        self.assertIn("async function exportWord()", export_runtime)
        self.assertIn("function exportPdf()", export_runtime)
        self.assertIn("function addPageAfter(page)", export_runtime)
        self.assertIn("function deleteContinuationPage(page)", export_runtime)
        self.assertIn("function splitTextElement(element, boundary)", export_runtime)
        self.assertIn("function splitOverflowingTable(table, boundary)", export_runtime)
        self.assertIn('type: "png"', export_runtime)

    def test_body_selection_is_deterministic_and_preserves_overflow(self):
        limit = HTML_BODY_RECORD_LIMITS["regulatory"]
        records = [
            {
                "record_id": f"deal-{index}",
                "event_date": f"2026-08-{index + 1:02d}",
                "title": f"交易 {index}",
                "source_rating": "A" if index == 0 else "B",
                "evidence_status": "primary" if index == 0 else "secondary",
                "sources": [{"url": f"https://example.com/{index}", "rating": "A" if index == 0 else "B"}],
            }
            for index in range(limit + 2)
        ]
        body, overflow = split_body_records(list(reversed(records)), limit)
        body_again, overflow_again = split_body_records(records, limit)
        self.assertEqual([row["record_id"] for row in body], [row["record_id"] for row in body_again])
        self.assertEqual([row["record_id"] for row in overflow], [row["record_id"] for row in overflow_again])
        self.assertIn("deal-0", {row["record_id"] for row in body})
        self.assertEqual(
            {row["record_id"] for row in body + overflow},
            {row["record_id"] for row in records},
        )
        with_missing = records + [{"record_id": "missing", "title": "缺失日期", "sources": []}]
        all_body, _ = split_body_records(with_missing, len(with_missing))
        self.assertEqual(all_body[-1]["record_id"], "missing")
        dated = [row["event_date"] for row in all_body[:-1]]
        self.assertEqual(dated, sorted(dated))

    def test_render_html_moves_overflow_into_cloned_appendix(self):
        limit = 7
        deals = [
            {
                "record_id": f"deal-{index}",
                "event_date": f"2026-08-{index + 1:02d}",
                "title": f"示例交易 {index}",
                "company": f"示例公司 {index}",
                "deal_type": "投融资",
                "amount_text": "未披露",
                "level_1_category": "创新药",
                "source_rating": "A",
                "evidence_status": "primary",
                "review_status": "approved",
                "sources": [{"name": "公司公告", "url": f"https://example.com/deal-{index}", "rating": "A", "evidence_status": "primary"}],
            }
            for index in range(limit + 2)
        ]
        model = {
            "title": "2026 年 8 月医疗健康行业月报",
            "report_month": MONTH,
            "month_label": "2026 年 8 月",
            "generated_at": "2026-09-01T09:00:00+08:00",
            "metadata": {"author": "测试团队", "data_as_of": "2026-08-31"},
            "records": {
                "deal": deals,
                "industry_news": [],
                "regulatory": [],
                "clinical": [],
                "capital_market": [],
                "policy": [],
                "calendar": [],
            },
            "sources": [source for row in deals for source in row["sources"]],
            "stats": {
                "deal_count": len(deals),
                "deal_amount_disclosed_count": 0,
                "deal_amount_disclosure_rate": 0,
                "regulatory_count": 0,
                "clinical_count": 0,
                "capital_market_count": 0,
                "coverage_day_count": 31,
                "monitor_article_count": 0,
                "deal_amounts_mn_by_currency": {},
                "deals_by_sector": {"创新药": len(deals)},
            },
            "analysis": {
                "executive_summary": "测试摘要",
                "regulatory_clinical_observation": "测试观察",
                "deal_observation": "测试交易观察",
                "capital_market_observation": "测试市场观察",
                "policy_observation": "测试政策观察",
                "investment_observations": [],
            },
            "qa_summary": {"status": "PASS", "warning_count": 0},
        }
        template_before = HTML_TEMPLATE_PATH.read_bytes()
        rendered = render_html(model)
        self.assertEqual(HTML_TEMPLATE_PATH.read_bytes(), template_before)
        self.assertGreater(rendered.count('<section class="page">'), HTML_TEMPLATE_PAGE_COUNT)
        self.assertIn("附录A、", rendered)
        self.assertIn("--eb-red: #c83f20", rendered)
        self.assertNotIn("report-shell", rendered)
        self.assertTrue(all(rendered.count(f'data-record-id="deal-{index}"') == 1 for index in range(limit + 2)))
        rendered_tables = re.findall(r'<table class="report-table">(.*?)</table>', rendered, re.DOTALL)
        for index, table in enumerate(rendered_tables):
            headers = re.findall(r"<th>(.*?)</th>", table, re.DOTALL)
            if index == 13:
                self.assertNotIn("日期", headers)
            else:
                self.assertEqual(headers[:2], ["序号", "日期"])
            rows = re.findall(r'<tr\b[^>]*data-record-id=.*?</tr>', table, re.DOTALL)
            dates = []
            for row in rows:
                cells = re.findall(r'<td\b[^>]*>(.*?)</td>', row, re.DOTALL)
                dates.append(re.sub(r"<.*?>", "", cells[1]).strip())
            dated = [value for value in dates if value != "—"]
            self.assertEqual(dated, sorted(dated))
            self.assertEqual(dates, dated + ["—"] * (len(dates) - len(dated)))

    def test_ambiguous_correction_is_not_applied(self):
        qa = new_qa(MONTH)
        deals = [
            {"record_id": "one", "record_type": "deal", "event_date": "2026-08-05", "title": "A公司融资", "deal_type": "融资", "sources": []},
            {"record_id": "two", "record_type": "deal", "event_date": "2026-08-05", "title": "A公司融资", "deal_type": "融资", "sources": []},
        ]
        result = apply_deal_corrections(
            deals,
            [
                {
                    "event_date": "2026-08-05",
                    "company": "A公司",
                    "deal_type": "融资",
                    "amount_text": "1亿元",
                    "source_url": "https://example.com/deal",
                    "source_rating": "A",
                    "evidence_status": "primary",
                    "review_status": "approved",
                    "_excel_row": 2,
                }
            ],
            qa,
        )
        self.assertTrue(all(not row.get("amount_text") for row in result))
        self.assertEqual(qa["errors"][0]["code"], "approved_deal_correction_unresolved")

    def test_unapproved_correction_is_not_applied(self):
        qa = new_qa(MONTH)
        deals = [{"record_id": "one", "record_type": "deal", "event_date": "2026-08-05", "title": "A公司融资", "deal_type": "融资", "sources": []}]
        result = apply_deal_corrections(
            deals,
            [{"match_event_id": "one", "amount_text": "1亿元", "review_status": "pending_review", "_excel_row": 2}],
            qa,
        )
        self.assertFalse(result[0].get("amount_text"))
        self.assertEqual(qa["warnings"][0]["code"], "deal_correction_not_approved")

    def test_amount_text_correction_clears_stale_numeric_value(self):
        qa = new_qa(MONTH)
        deals = [
            {
                "record_id": "one",
                "record_type": "deal",
                "event_date": "2026-08-05",
                "title": "A公司完成融资",
                "deal_type": "投融资",
                "financing_round": "A轮",
                "amount_text": "22亿美元",
                "amount_value_mn": 2200.0,
                "currency": "USD",
                "sources": [],
            }
        ]
        result = apply_deal_corrections(
            deals,
            [
                {
                    "match_event_id": "one",
                    "amount_text": "数千万元人民币",
                    "amount_value_mn": None,
                    "currency": "CNY",
                    "deal_type": "并购",
                    "financing_round": "",
                    "source_url": "https://example.com/deal",
                    "source_rating": "A",
                    "evidence_status": "primary",
                    "review_status": "approved",
                    "_excel_row": 2,
                }
            ],
            qa,
        )
        self.assertIsNone(result[0]["amount_value_mn"])
        self.assertEqual(result[0]["currency"], "CNY")
        self.assertEqual(result[0]["financing_round"], "")

    def test_distinct_records_on_same_index_page_are_retained(self):
        records = [
            {"record_type": "regulatory", "title": "药物A获批", "sources": [{"url": "https://example.com/index"}]},
            {"record_type": "regulatory", "title": "药物B获批", "sources": [{"url": "https://example.com/index"}]},
        ]
        self.assertEqual(len(dedupe_records(records)), 2)

    def test_model_gate_rejects_unapproved_or_unverified_records(self):
        with self.assertRaisesRegex(MonthlyReportError, "未通过发布门槛"):
            assert_model_publication_gate(
                {
                    "industry_news": [
                        {
                            "record_id": "candidate-1",
                            "record_type": "industry_news",
                            "event_date": "2026-08-05",
                            "title": "自动候选",
                            "review_status": "pending_review",
                            "evidence_status": "unverified",
                            "sources": [
                                {
                                    "url": "https://example.com/candidate",
                                    "rating": "B",
                                    "evidence_status": "unverified",
                                }
                            ],
                        }
                    ]
                }
            )

    def test_approved_invalid_supplement_blocks_generation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = create_runtime(root)
            selection = create_selection(root / "selection.yaml", corrupt_regulatory=True)

            with self.assertRaises(MonthlyReportError):
                generate_report(MONTH, runtime, selection=selection, no_llm=True)
            qa_path = runtime / "reports" / MONTH / "qa.json"
            qa = json.loads(qa_path.read_text(encoding="utf-8"))
            self.assertEqual(qa["status"], "BLOCK")
            self.assertIn("approved_supplement_invalid", {item["code"] for item in qa["errors"]})

    def test_end_to_end_without_llm(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = create_runtime(root)
            selection = create_selection(root / "selection.yaml")
            template_before = HTML_TEMPLATE_PATH.read_bytes()
            result = generate_report(MONTH, runtime, selection=selection, no_llm=True, with_html=True)
            self.assertEqual(HTML_TEMPLATE_PATH.read_bytes(), template_before)
            paths = {key: Path(value) for key, value in result["paths"].items()}
            self.assertTrue(paths["markdown"].is_file())
            self.assertTrue(paths["html"].is_file())
            bundle = json.loads(paths["bundle"].read_text(encoding="utf-8"))
            qa = json.loads(paths["qa"].read_text(encoding="utf-8"))
            self.assertEqual(bundle["stats"]["deal_count"], 1)
            self.assertEqual(bundle["stats"]["monitor_article_count"], 0)
            self.assertEqual(bundle["records"]["deal"][0]["amount_value_mn"], 200.0)
            self.assertEqual(bundle["stats"]["regulatory_count"], 1)
            self.assertEqual(bundle["stats"]["clinical_count"], 1)
            self.assertEqual(qa["status"], "WARN")
            self.assertEqual(
                qa["metrics"]["publication_gate"]["by_origin"]["selection"],
                {"candidates": 2, "published": 1, "excluded": 1, "blocked": 0},
            )
            rendered_html = paths["html"].read_text(encoding="utf-8")
            template = template_before.decode("utf-8")
            validate_rendered_html_contract(template, rendered_html)
            with self.assertRaisesRegex(MonthlyReportError, "改变了光大模板原件的 CSS"):
                validate_rendered_html_contract(template, rendered_html.replace("--ink: #171717", "--ink: #000000", 1))
            with self.assertRaisesRegex(MonthlyReportError, "原件之外的 CSS 类"):
                validate_rendered_html_contract(
                    template,
                    rendered_html.replace('class="editable"', 'class="editable rogue-layout"', 1),
                )
            self.assertNotIn("<script src=", rendered_html)
            self.assertNotIn("<link rel=\"stylesheet\"", rendered_html)
            self.assertNotIn(REPORT_EXPORT_RUNTIME_ANCHOR, rendered_html)
            self.assertNotIn("data-template-preview-runtime", rendered_html)
            self.assertIn('<script data-runtime="docx">', rendered_html)
            self.assertIn('<script data-runtime="report-export">', rendered_html)
            self.assertIn("function addPageAfter(page)", rendered_html)
            self.assertIn("function deleteContinuationPage(page)", rendered_html)
            self.assertEqual(
                re.findall(r'<button\b[^>]*data-action="([^"]+)"[^>]*>(.*?)</button>', rendered_html, re.DOTALL)[:4],
                [
                    ("toggle-edit", "在线修改"),
                    ("export-markdown", "导出 Markdown"),
                    ("export-word", "导出 Word"),
                    ("export-pdf", "导出 PDF"),
                ],
            )
            self.assertIn("--eb-red: #c83f20", rendered_html)
            self.assertIn("光大医疗及相关业务基金部", rendered_html)
            self.assertNotIn("guangda-1", rendered_html)
            self.assertNotIn("--navy", rendered_html)
            self.assertNotIn("report-shell", rendered_html)
            self.assertIn("https://clinicaltrials.gov/study/NCT00000001", rendered_html)
            page_count = rendered_html.count('<section class="page">')
            self.assertGreaterEqual(page_count, HTML_TEMPLATE_PAGE_COUNT)
            self.assertEqual(rendered_html.count('<div class="page-header">'), page_count)
            self.assertEqual(rendered_html.count('<div class="page-footer">'), page_count)
            self.assertEqual(rendered_html.count("data:image/png;base64,"), page_count)
            checks = {item["name"]: item["passed"] for item in qa["checks"]}
            self.assertTrue(checks["markdown_section_contract"])
            self.assertTrue(checks["html_section_contract"])
            self.assertTrue(checks["html_model_counts"])
            self.assertTrue(checks["markdown_title"])
            self.assertTrue(checks["html_title"])
            self.assertTrue(checks["html_record_coverage"])
            self.assertTrue(checks["fact_dates_complete"])
            self.assertTrue(checks["html_export_runtime"])
            with sqlite3.connect(runtime / "intelligence" / "healthcare_intelligence.sqlite3") as connection:
                row = connection.execute("SELECT status, html_path FROM monthly_reports WHERE report_month=?", (MONTH,)).fetchone()
                self.assertEqual(row[0], "draft")
                self.assertEqual(row[1], str(paths["html"]))

    def test_markdown_only_generation_skips_html(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = create_runtime(root)
            selection = create_selection(root / "selection.yaml")
            result = generate_report(MONTH, runtime, selection=selection, no_llm=True)
            self.assertFalse(result["html_generated"])
            paths = {key: Path(value) for key, value in result["paths"].items()}
            self.assertTrue(paths["markdown"].is_file())
            self.assertNotIn("html", paths)
            html_candidate = paths["markdown"].parent / f"healthcare_monthly_{MONTH}.html"
            self.assertFalse(html_candidate.is_file())
            markdown_text = paths["markdown"].read_text(encoding="utf-8")
            self.assertIn("## 附录：数据口径与来源", markdown_text)
            self.assertIn("### 来源索引", markdown_text)
            self.assertIn("https://clinicaltrials.gov/study/NCT00000001", markdown_text)
            self.assertNotIn("| — |", markdown_text.split("## 附录")[0])

    def test_md_source_raises_on_missing_url(self):
        from monthly_report import md_source, MonthlyReportError
        record = {"record_id": "test-1", "sources": [{"name": "无链接来源", "url": "", "rating": "A", "evidence_status": "primary"}]}
        with self.assertRaisesRegex(MonthlyReportError, "缺少有效 HTTP.S. 原文链接"):
            md_source(record)


if __name__ == "__main__":
    unittest.main()
