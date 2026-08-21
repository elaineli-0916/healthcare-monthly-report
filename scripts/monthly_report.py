#!/usr/bin/env python3
"""Core data, validation, analysis, and rendering for healthcare monthly reports."""

from __future__ import annotations

import calendar
import datetime as dt
import hashlib
import html
import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlsplit


SKILL_ROOT = Path(__file__).resolve().parent.parent
HTML_TEMPLATE_PATH = SKILL_ROOT / "assets" / "everbright_medical_monthly_report_template.html"
DOCX_RUNTIME_PATH = SKILL_ROOT / "assets" / "vendor" / "docx-9.6.1.iife.js"
REPORT_EXPORT_RUNTIME_PATH = SKILL_ROOT / "assets" / "report_export_runtime.js"
SCHEMA_VERSION = "1.0"
DEAL_PATTERN = re.compile(r"投融资|融资|并购|合作授权|授权合作|\bBD\b|收购|交易", re.IGNORECASE)
MONTH_PATTERN = re.compile(r"^\d{4}-\d{2}$")
DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")
VALID_RATINGS = {"A", "B", "C"}
VALID_EVIDENCE = {"primary", "secondary", "corroborated", "unverified"}
VALID_REVIEW = {"approved", "pending_review", "draft", "rejected"}

HTML_TEMPLATE_SHA256 = "4ecfc329b129ca4a464d1fe1abf221b1c759c1e8cf6b3697f275d5b7f6d9aec0"
HTML_TEMPLATE_PAGE_COUNT = 10
HTML_TEMPLATE_TABLE_COUNT = 14
HTML_TEMPLATE_FACT_TABLE_COUNT = 13
REPORT_EXPORT_RUNTIME_ANCHOR = "<!-- REPORT_EXPORT_RUNTIME -->"
TEMPLATE_PREVIEW_RUNTIME_START = "<!-- TEMPLATE_PREVIEW_RUNTIME_START -->"
TEMPLATE_PREVIEW_RUNTIME_END = "<!-- TEMPLATE_PREVIEW_RUNTIME_END -->"
TEMPLATE_PREVIEW_RUNTIME_BLOCK = f'''{TEMPLATE_PREVIEW_RUNTIME_START}
<script data-template-preview-runtime="docx" src="./vendor/docx-9.6.1.iife.js"></script>
<script data-template-preview-runtime="report-export" src="./report_export_runtime.js"></script>
{TEMPLATE_PREVIEW_RUNTIME_END}'''
DOCX_RUNTIME_SHA256 = "ecef72931c98461fc327aa6e95867820aced5db4c3d971ac5ad38ccda21dd360"
REPORT_EXPORT_RUNTIME_SHA256 = "60b1bc882bbf2abf83fefbc990df6ad894831ac51bee077156e63776ffe2849d"
HTML_PAGE_PATTERN = re.compile(r'<!-- 第 \d+ 页：.*? -->\s*<section class="page">.*?</section>', re.DOTALL)
HTML_TEMPLATE_STATIC_MARKERS = (
    "--eb-red: #c83f20",
    '<section class="page">',
    '<div class="page-header">',
    '<div class="page-footer">',
    '<table class="report-table">',
    "data:image/png;base64,",
    "光大医疗及相关业务基金部",
    "@page { size: A4 portrait; margin: 0; }",
    'data-action="toggle-edit"',
    'data-action="export-markdown"',
    'data-action="export-word"',
    'data-action="export-pdf"',
    ".page-edit-controls",
    REPORT_EXPORT_RUNTIME_ANCHOR,
)
HTML_TEMPLATE_DEMO_MARKERS = (
    "示例生物科技",
    "示例医药集团",
    "示例创新药公司",
    "示例 CGT 公司",
    "示例器械公司",
    "示例手术机器人公司",
    "示例数字医疗公司",
    "示例连锁诊所",
    "示例医美公司",
    "示例口腔公司",
    "示例医疗科技",
    "示例创新药企",
    "示例生物医药",
    "示例重大产品发布",
    "示例产业合作",
    "示例行业数据",
    "示例：",
)
MARKDOWN_SECTION_HEADINGS = (
    "## 执行摘要",
    "## 1、监管审批与临床进展",
    "## 2、一级市场投融资、BD 与并购",
    "## 3、二级市场与资本市场事件",
    "## 4、政策与行业主要动态",
    "## 5、投资观察与下月日历",
    "## 附录：数据口径与来源",
)
HTML_BODY_RECORD_LIMITS = {
    "regulatory": 3,
    "clinical": 3,
    "capital_market": 6,
    "policy": 2,
    "industry_news": 1,
    "calendar": 0,
}

SECTOR_LABELS = ("创新药", "医疗器械", "医疗服务", "消费医疗与医美", "其他/综合")

COMMON_SOURCE_COLUMNS = [
    "source_name",
    "source_url",
    "source_rating",
    "evidence_status",
    "review_status",
    "notes",
]

SHEET_SCHEMAS: dict[str, list[str]] = {
    "metadata": ["key", "value", "description"],
    "deal_corrections": [
        "match_event_id",
        "match_source_url",
        "event_date",
        "company",
        "deal_type",
        "financing_round",
        "amount_text",
        "amount_value_mn",
        "currency",
        "investors",
        "counterparties",
        "asset",
        "upfront_value_mn",
        "milestone_value_mn",
        *COMMON_SOURCE_COLUMNS,
    ],
    "regulatory": [
        "record_id",
        "event_date",
        "company",
        "product_name",
        "indication",
        "regulator",
        "region",
        "application_type",
        "decision",
        "effective_date",
        "title",
        "level_1_category",
        "level_2_category",
        *COMMON_SOURCE_COLUMNS,
    ],
    "clinical": [
        "record_id",
        "event_date",
        "company",
        "sponsor",
        "product_name",
        "target",
        "indication",
        "trial_id",
        "clinical_phase",
        "recruitment_status",
        "enrollment",
        "primary_endpoint",
        "data_highlight",
        "title",
        "level_1_category",
        "level_2_category",
        *COMMON_SOURCE_COLUMNS,
    ],
    "capital_markets": [
        "record_id",
        "event_date",
        "company",
        "ticker",
        "market",
        "event_type",
        "progress",
        "monthly_return_pct",
        "benchmark_return_pct",
        "amount_text",
        "amount_value_mn",
        "currency",
        "title",
        "level_1_category",
        "level_2_category",
        *COMMON_SOURCE_COLUMNS,
    ],
    "policy": [
        "record_id",
        "event_date",
        "issuer",
        "title",
        "effective_date",
        "scope",
        "impact_summary",
        "level_1_category",
        "level_2_category",
        *COMMON_SOURCE_COLUMNS,
    ],
    "calendar": [
        "record_id",
        "expected_date",
        "event_type",
        "company",
        "asset",
        "catalyst",
        "title",
        *COMMON_SOURCE_COLUMNS,
    ],
}

SHEET_RECORD_TYPES = {
    "regulatory": "regulatory",
    "clinical": "clinical",
    "capital_markets": "capital_market",
    "policy": "policy",
    "calendar": "calendar",
}

RECORD_TYPE_TO_SHEET = {record_type: sheet for sheet, record_type in SHEET_RECORD_TYPES.items()}

SELECTION_OVERRIDE_FIELDS = {
    "company",
    "deal_type",
    "financing_round",
    "amount_text",
    "amount_value_mn",
    "currency",
    "investors",
    "counterparties",
    "asset",
    "level_1_category",
    "level_2_category",
}

REQUIRED_ROW_FIELDS = {
    "regulatory": ("event_date", "title", "source_url"),
    "clinical": ("event_date", "title", "source_url"),
    "capital_markets": ("event_date", "title", "source_url"),
    "policy": ("event_date", "title", "source_url"),
    "calendar": ("expected_date", "title", "source_url"),
}


class MonthlyReportError(RuntimeError):
    """Raised when a blocking validation or rendering error occurs."""


def new_qa(month: str) -> dict[str, Any]:
    return {
        "report_month": month,
        "status": "PASS",
        "errors": [],
        "warnings": [],
        "metrics": {},
        "checks": [],
    }


def qa_error(qa: dict[str, Any], code: str, message: str, **context: Any) -> None:
    qa["errors"].append({"code": code, "message": message, **context})


def qa_warn(qa: dict[str, Any], code: str, message: str, **context: Any) -> None:
    qa["warnings"].append({"code": code, "message": message, **context})


def update_publication_gate(
    qa: dict[str, Any],
    origin: str,
    *,
    candidates: int = 0,
    published: int = 0,
    excluded: int = 0,
    blocked: int = 0,
) -> None:
    gate = qa["metrics"].setdefault(
        "publication_gate",
        {"candidates": 0, "published": 0, "excluded": 0, "blocked": 0, "by_origin": {}},
    )
    origin_counts = gate["by_origin"].setdefault(
        origin,
        {"candidates": 0, "published": 0, "excluded": 0, "blocked": 0},
    )
    for key, value in {
        "candidates": candidates,
        "published": published,
        "excluded": excluded,
        "blocked": blocked,
    }.items():
        gate[key] += value
        origin_counts[key] += value


def finalize_qa(qa: dict[str, Any]) -> dict[str, Any]:
    qa["status"] = "BLOCK" if qa["errors"] else "WARN" if qa["warnings"] else "PASS"
    return qa


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dt.datetime, dt.date)):
        return value.date().isoformat() if isinstance(value, dt.datetime) else value.isoformat()
    return re.sub(r"\s+", " ", str(value)).strip()


def stable_id(prefix: str, *parts: Any) -> str:
    payload = "\x1f".join(clean_text(part).casefold() for part in parts)
    return f"{prefix}_{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:24]}"


def parse_month(month: str) -> tuple[dt.date, dt.date]:
    if not MONTH_PATTERN.fullmatch(month):
        raise ValueError("月份格式应为 YYYY-MM")
    year, mon = (int(part) for part in month.split("-"))
    if not 1 <= mon <= 12:
        raise ValueError("月份格式应为 YYYY-MM")
    start = dt.date(year, mon, 1)
    end = dt.date(year, mon, calendar.monthrange(year, mon)[1])
    return start, end


def extract_date(value: Any) -> str:
    text = clean_text(value)
    match = DATE_PATTERN.search(text)
    return match.group(0) if match else ""


def is_http_url(value: Any) -> bool:
    text = clean_text(value)
    if not text:
        return False
    try:
        parsed = urlsplit(text)
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def normalize_sector(value: Any) -> str:
    text = re.sub(r"^\d+(?:\.\d+)?[.、]?\s*", "", clean_text(value))
    if text in SECTOR_LABELS:
        return text
    for label in SECTOR_LABELS:
        if label != "其他/综合" and label in text:
            return label
    return "其他/综合"


def safe_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = clean_text(value).replace(",", "").replace("%", "")
    try:
        return float(text)
    except ValueError:
        return None


def extract_amount(text: Any) -> tuple[float | None, str]:
    """Return disclosed amount in millions and currency when safely parseable."""
    value = clean_text(text)
    if not value or re.search(r"未披露|不予披露|保密", value):
        return None, ""
    currency = ""
    if re.search(r"美元|USD|US\$|\$", value, re.IGNORECASE):
        currency = "USD"
    elif re.search(r"港元|港币|HKD|HK\$", value, re.IGNORECASE):
        currency = "HKD"
    elif re.search(r"欧元|EUR|€", value, re.IGNORECASE):
        currency = "EUR"
    elif re.search(r"人民币|CNY|RMB|亿元|万元|元", value, re.IGNORECASE):
        currency = "CNY"
    match = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*(billion|million|亿|千万|百万|万)", value, re.IGNORECASE)
    if not match:
        return None, currency
    number = float(match.group(1))
    unit = match.group(2).lower()
    multiplier = {
        "billion": 1000.0,
        "million": 1.0,
        "亿": 100.0,
        "千万": 10.0,
        "百万": 1.0,
        "万": 0.01,
    }[unit]
    return number * multiplier, currency


def extract_amount_text(text: Any) -> str:
    value = clean_text(text)
    match = re.search(
        r"(?:约|逾|超|近|最高)?\s*[¥￥$€]?\s*[0-9]+(?:\.[0-9]+)?\s*(?:亿元|千万(?:元)?|百万元|万元|亿|万|billion|million)\s*(?:人民币|美元|港元|欧元|USD|HKD|CNY|EUR)?",
        value,
        re.IGNORECASE,
    )
    return clean_text(match.group(0)) if match else ""


def _json_object(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(clean_text(value) or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def _record_date(record: dict[str, Any]) -> str:
    return extract_date(record.get("event_date") or record.get("expected_date") or record.get("published_at"))


def _fact_date(record: dict[str, Any]) -> str:
    """Return the displayed fact date without substituting a publication date for an event date."""
    record_type = clean_text(record.get("record_type"))
    if record_type == "calendar":
        return extract_date(record.get("expected_date"))
    if record_type == "industry_news":
        return extract_date(record.get("event_date") or record.get("published_at"))
    return extract_date(record.get("event_date"))


def _fact_display_sort_key(record: dict[str, Any]) -> tuple[Any, ...]:
    date = _fact_date(record)
    return (not bool(date), date, clean_text(record.get("record_id")))


def _sort_fact_records(records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(records, key=_fact_display_sort_key)


def _source_link(record: dict[str, Any]) -> tuple[str, str]:
    sources = record.get("sources") or []
    if isinstance(sources, list) and sources:
        first = sources[0] if isinstance(sources[0], dict) else {}
        return clean_text(first.get("name")), clean_text(first.get("url"))
    return clean_text(record.get("source_name")), clean_text(record.get("source_url"))


def _record_key(record: dict[str, Any]) -> tuple[str, str, str]:
    _, url = _source_link(record)
    title = re.sub(r"\W+", "", clean_text(record.get("title")).casefold())
    if url:
        return (record.get("record_type", ""), "url", f"{url.casefold().rstrip('/')}|{title[:120]}")
    return (record.get("record_type", ""), _record_date(record), title[:120])


def dedupe_records(records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    priority = {"sqlite": 0, "dashboard": 1, "digest": 2, "supplement": 0}
    selected: dict[tuple[str, str, str], dict[str, Any]] = {}
    for record in records:
        key = _record_key(record)
        current = selected.get(key)
        if current is None:
            selected[key] = record
            continue
        old_rank = priority.get(clean_text(current.get("origin_type")), 9)
        new_rank = priority.get(clean_text(record.get("origin_type")), 9)
        winner, loser = (record, current) if new_rank < old_rank else (current, record)
        merged_from = list(winner.get("merged_from") or [])
        loser_id = clean_text(loser.get("record_id"))
        if loser_id and loser_id not in merged_from:
            merged_from.append(loser_id)
        winner["merged_from"] = merged_from
        selected[key] = winner
    return list(selected.values())


def _read_excel_rows(path: Path, qa: dict[str, Any]) -> tuple[dict[str, str], dict[str, list[dict[str, Any]]]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise MonthlyReportError("读取 Excel 需要 openpyxl；请使用 Codex 工作区 Python 或安装 openpyxl") from exc

    if not path.is_file():
        qa_error(qa, "supplement_missing", f"补充数据包不存在：{path}")
        return {}, {}
    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:
        qa_error(qa, "supplement_invalid", f"无法读取 Excel：{exc}")
        return {}, {}

    rows_by_sheet: dict[str, list[dict[str, Any]]] = {}
    missing_sheets = [name for name in SHEET_SCHEMAS if name not in workbook.sheetnames]
    for name in missing_sheets:
        qa_error(qa, "sheet_missing", f"缺少 Sheet：{name}", sheet=name)

    for sheet_name, expected in SHEET_SCHEMAS.items():
        if sheet_name not in workbook.sheetnames:
            continue
        worksheet = workbook[sheet_name]
        row_iter = worksheet.iter_rows(values_only=True)
        header_row = next(row_iter, None)
        headers = [clean_text(value) for value in (header_row or [])]
        missing_columns = [column for column in expected if column not in headers]
        if missing_columns:
            qa_error(
                qa,
                "columns_missing",
                f"Sheet {sheet_name} 缺少列：{', '.join(missing_columns)}",
                sheet=sheet_name,
                columns=missing_columns,
            )
            continue
        rows: list[dict[str, Any]] = []
        for excel_row, values in enumerate(row_iter, start=2):
            record = {headers[index]: values[index] if index < len(values) else None for index in range(len(headers))}
            if not any(clean_text(record.get(column)) for column in expected):
                continue
            record["_excel_row"] = excel_row
            rows.append(record)
        rows_by_sheet[sheet_name] = rows
        if sheet_name != "metadata" and not rows:
            qa_warn(qa, "sheet_empty", f"Sheet {sheet_name} 没有业务记录", sheet=sheet_name)

    metadata: dict[str, str] = {}
    for row in rows_by_sheet.get("metadata", []):
        key = clean_text(row.get("key"))
        if key:
            metadata[key] = clean_text(row.get("value"))
    return metadata, rows_by_sheet


def _normalize_supplement_record(
    sheet: str,
    row: dict[str, Any],
    month: str,
    source_path: Path,
    qa: dict[str, Any],
) -> dict[str, Any] | None:
    normalized = {key: clean_text(value) for key, value in row.items() if not key.startswith("_")}
    row_number = row.get("_excel_row")
    review = normalized.get("review_status", "") or "pending_review"
    if review not in VALID_REVIEW:
        review = "pending_review"
    normalized["review_status"] = review
    if review != "approved":
        return None

    date_field = "expected_date" if sheet == "calendar" else "event_date"
    normalized[date_field] = extract_date(normalized.get(date_field))
    missing = [field for field in REQUIRED_ROW_FIELDS[sheet] if not clean_text(normalized.get(field))]
    date_value = normalized.get(date_field, "")
    invalid_reasons = [f"缺少 {field}" for field in missing]
    if date_value:
        start, end = parse_month(month)
        parsed = dt.date.fromisoformat(date_value)
        if sheet == "calendar":
            next_start = end + dt.timedelta(days=1)
            next_end = dt.date(next_start.year, next_start.month, calendar.monthrange(next_start.year, next_start.month)[1])
            if not next_start <= parsed <= next_end:
                invalid_reasons.append("预计日期不在报告月的下一个自然月")
        elif not start <= parsed <= end:
            invalid_reasons.append("事件日期不在报告月份")
    rating = normalized.get("source_rating", "").upper()
    if rating not in VALID_RATINGS:
        invalid_reasons.append("来源等级无效")
    elif rating == "C":
        invalid_reasons.append("C 级来源只能用于发现候选")
    normalized["source_rating"] = rating
    evidence = normalized.get("evidence_status", "")
    if evidence not in VALID_EVIDENCE:
        invalid_reasons.append("证据状态无效")
    elif evidence == "unverified":
        invalid_reasons.append("证据仍为 unverified")
    normalized["evidence_status"] = evidence
    if not is_http_url(normalized.get("source_url")):
        invalid_reasons.append("缺少有效 HTTP(S) 原文链接")
    if invalid_reasons:
        qa_error(
            qa,
            "approved_supplement_invalid",
            f"Sheet {sheet} 第 {row_number} 行已批准但不满足发布条件：{'；'.join(dict.fromkeys(invalid_reasons))}",
            sheet=sheet,
            row=row_number,
            reasons=list(dict.fromkeys(invalid_reasons)),
        )
        return None
    record_type = SHEET_RECORD_TYPES[sheet]
    title = normalized.get("title") or normalized.get("catalyst") or ""
    normalized.update(
        {
            "record_type": record_type,
            "record_id": normalized.get("record_id")
            or stable_id(record_type[:3], date_value, title, normalized.get("company"), normalized.get("source_url")),
            "origin_type": "supplement",
            "origin_ref": f"{source_path.name}#{sheet}!{row_number}",
            "sources": [
                {
                    "name": normalized.get("source_name", ""),
                    "url": normalized.get("source_url", ""),
                    "rating": normalized.get("source_rating", ""),
                    "evidence_status": normalized.get("evidence_status", ""),
                }
            ],
        }
    )
    return normalized


def load_supplement(path: Path | None, month: str, qa: dict[str, Any]) -> dict[str, Any]:
    if path is None:
        qa_warn(qa, "supplement_not_provided", "未提供 Excel 补充数据包，将生成监控数据版草稿")
        return {"metadata": {}, "records": defaultdict(list), "deal_corrections": []}
    metadata, rows_by_sheet = _read_excel_rows(path, qa)
    if metadata.get("report_month") and metadata["report_month"] != month:
        qa_error(qa, "metadata_month_mismatch", "metadata.report_month 与命令月份不一致")
    records: dict[str, list[dict[str, Any]]] = defaultdict(list)
    candidate_count = 0
    published_count = 0
    blocked_count = 0
    for sheet in SHEET_RECORD_TYPES:
        for row in rows_by_sheet.get(sheet, []):
            candidate_count += 1
            errors_before = len(qa["errors"])
            normalized = _normalize_supplement_record(sheet, row, month, path, qa)
            if normalized:
                records[normalized["record_type"]].append(normalized)
                published_count += 1
            elif len(qa["errors"]) > errors_before:
                blocked_count += 1
    excluded_count = candidate_count - published_count - blocked_count
    update_publication_gate(
        qa,
        "supplement",
        candidates=candidate_count,
        published=published_count,
        excluded=excluded_count,
        blocked=blocked_count,
    )
    if excluded_count:
        qa_warn(
            qa,
            "supplement_candidates_excluded",
            f"Excel 中 {excluded_count} 条未批准候选已排除，不会进入正文或附录",
            count=excluded_count,
        )
    corrections = []
    for row in rows_by_sheet.get("deal_corrections", []):
        correction = {key: clean_text(value) for key, value in row.items() if not key.startswith("_")}
        correction["_excel_row"] = row.get("_excel_row")
        correction["amount_value_mn"] = safe_float(row.get("amount_value_mn"))
        correction["upfront_value_mn"] = safe_float(row.get("upfront_value_mn"))
        correction["milestone_value_mn"] = safe_float(row.get("milestone_value_mn"))
        correction["review_status"] = correction.get("review_status") or "pending_review"
        corrections.append(correction)
    return {"metadata": metadata, "records": records, "deal_corrections": corrections}


def _sqlite_tables(connection: sqlite3.Connection) -> set[str]:
    return {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _sqlite_event_record(connection: sqlite3.Connection, row: sqlite3.Row, db_path: Path) -> dict[str, Any]:
    details = _json_object(row["details_json"] if "details_json" in row.keys() else "{}")
    sources: list[dict[str, Any]] = []
    level_1 = clean_text(details.get("level_1_category"))
    level_2 = clean_text(details.get("level_2_category"))
    if {"event_sources", "articles"}.issubset(_sqlite_tables(connection)):
        linked = connection.execute(
            """SELECT a.source_name, a.canonical_url, a.source_rating,
                      a.level_1_category, a.level_2_category, es.evidence_status
               FROM event_sources es JOIN articles a ON a.id=es.article_id
               WHERE es.event_id=? ORDER BY a.source_rating, a.published_at""",
            (row["id"],),
        ).fetchall()
        for item in linked:
            sources.append(
                {
                    "name": clean_text(item["source_name"]),
                    "url": clean_text(item["canonical_url"]),
                    "rating": clean_text(item["source_rating"]),
                    "evidence_status": clean_text(item["evidence_status"]),
                }
            )
            level_1 = level_1 or clean_text(item["level_1_category"])
            level_2 = level_2 or clean_text(item["level_2_category"])
    amount_text = clean_text(row["amount_text"] if "amount_text" in row.keys() else details.get("amount_text"))
    amount_value, currency = extract_amount(amount_text)
    return {
        "record_id": clean_text(row["id"]),
        "record_type": "deal",
        "event_date": extract_date(row["event_date"]),
        "title": clean_text(row["title"]),
        "company": clean_text(details.get("company_name") or details.get("company")),
        "deal_type": clean_text(row["event_type"]),
        "financing_round": clean_text(row["financing_round"] if "financing_round" in row.keys() else ""),
        "amount_text": amount_text,
        "amount_value_mn": amount_value,
        "currency": clean_text(details.get("currency")) or currency,
        "investors": clean_text(details.get("investors")),
        "counterparties": clean_text(details.get("counterparties") or details.get("partner")),
        "asset": clean_text(details.get("asset") or details.get("product_name")),
        "level_1_category": level_1,
        "level_2_category": level_2,
        "source_rating": sources[0].get("rating", "") if sources else "B",
        "evidence_status": sources[0].get("evidence_status", "") if sources else "unverified",
        "review_status": clean_text(row["review_status"] if "review_status" in row.keys() else ""),
        "sources": sources,
        "origin_type": "sqlite",
        "origin_ref": f"{db_path.name}#events:{row['id']}",
    }


def _article_record(
    article: dict[str, Any],
    origin_type: str,
    origin_ref: str,
    *,
    force_industry_news: bool = False,
) -> dict[str, Any]:
    title = clean_text(article.get("title"))
    summary = clean_text(article.get("summary") or article.get("abstract"))
    source_name = clean_text(article.get("source_name") or article.get("source"))
    source_url = clean_text(article.get("canonical_url") or article.get("source_url") or article.get("url"))
    rating = clean_text(article.get("source_rating") or "B")
    evidence = clean_text(article.get("evidence_status")) or "secondary"
    published_at = clean_text(article.get("published_at") or article.get("publish_time") or article.get("time"))
    event_type = clean_text(article.get("event_type"))
    record_type = (
        "industry_news"
        if force_industry_news
        else "deal" if DEAL_PATTERN.search(event_type + " " + title) else "industry_news"
    )
    amount_text = clean_text(article.get("amount_text")) or extract_amount_text(title + " " + summary)
    amount_value, currency = extract_amount(amount_text)
    identifier = clean_text(article.get("id")) or stable_id("art", published_at, title, source_url)
    return {
        "record_id": identifier if record_type == "industry_news" else stable_id("deal", published_at, title, source_url),
        "record_type": record_type,
        "event_date": extract_date(published_at),
        "published_at": published_at,
        "title": title,
        "summary": summary,
        "company": clean_text(article.get("company") or article.get("company_name")),
        "deal_type": event_type,
        "amount_text": amount_text,
        "amount_value_mn": amount_value,
        "currency": currency,
        "level_1_category": clean_text(article.get("level_1_category")),
        "level_2_category": clean_text(article.get("level_2_category")),
        "source_rating": rating,
        "evidence_status": evidence,
        "review_status": clean_text(article.get("review_status")),
        "sources": [{"name": source_name, "url": source_url, "rating": rating, "evidence_status": evidence}],
        "origin_type": origin_type,
        "origin_ref": origin_ref,
    }


def _load_sqlite(db_path: Path, month: str, qa: dict[str, Any]) -> tuple[list[dict[str, Any]], set[str]]:
    records: list[dict[str, Any]] = []
    coverage_days: set[str] = set()
    if not db_path.is_file():
        return records, coverage_days
    start, end = parse_month(month)
    connection = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        tables = _sqlite_tables(connection)
        if "report_runs" in tables:
            rows = connection.execute(
                "SELECT report_date FROM report_runs WHERE report_date BETWEEN ? AND ?",
                (start.isoformat(), end.isoformat()),
            ).fetchall()
            coverage_days.update(extract_date(row[0]) for row in rows if extract_date(row[0]))
        if "events" in tables:
            event_rows = connection.execute(
                "SELECT * FROM events WHERE event_date BETWEEN ? AND ? ORDER BY event_date DESC",
                (start.isoformat(), end.isoformat()),
            ).fetchall()
            for row in event_rows:
                if clean_text(row["event_family"]) == "financing" or DEAL_PATTERN.search(clean_text(row["event_type"])):
                    records.append(_sqlite_event_record(connection, row, db_path))
        if "articles" in tables:
            article_rows = connection.execute(
                """SELECT * FROM articles
                   WHERE substr(replace(published_at, 'T', ' '), 1, 10) BETWEEN ? AND ?
                   ORDER BY published_at DESC""",
                (start.isoformat(), end.isoformat()),
            ).fetchall()
            for row in article_rows:
                article = dict(row)
                article_date = extract_date(article.get("published_at"))
                if article_date:
                    coverage_days.add(article_date)
                raw = _json_object(article.get("raw_json"))
                merged = {**raw, **article}
                records.append(
                    _article_record(
                        merged,
                        "sqlite",
                        f"{db_path.name}#articles:{article['id']}",
                        force_industry_news="events" in tables,
                    )
                )
    except sqlite3.DatabaseError as exc:
        qa_warn(qa, "sqlite_read_failed", f"读取监控 SQLite 失败，将尝试看板数据：{exc}")
    finally:
        connection.close()
    return records, coverage_days


def _load_dashboards(runtime: Path, month: str, qa: dict[str, Any]) -> tuple[list[dict[str, Any]], set[str], int]:
    records: list[dict[str, Any]] = []
    coverage_days: set[str] = set()
    failure_count = 0
    data_root = runtime / "data"
    for directory in sorted(data_root.glob(f"{month}-*")):
        dashboard = directory / "dashboard-data.json"
        if not dashboard.is_file():
            continue
        try:
            payload = json.loads(dashboard.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            qa_warn(qa, "dashboard_invalid", f"无法读取 {dashboard}: {exc}")
            continue
        coverage_days.add(directory.name[:10])
        failure_count += len(payload.get("failures") or [])
        for index, article in enumerate(payload.get("articles") or []):
            if isinstance(article, dict):
                records.append(_article_record(article, "dashboard", f"{dashboard.name}:{directory.name}:{index + 1}"))
    return records, coverage_days, failure_count


def _load_digest_fallback(runtime: Path, month: str, qa: dict[str, Any]) -> tuple[list[dict[str, Any]], set[str]]:
    records: list[dict[str, Any]] = []
    coverage_days: set[str] = set()
    for directory in sorted((runtime / "data").glob(f"{month}-*")):
        digest = directory / "digest.txt"
        if not digest.is_file():
            continue
        text = digest.read_text(encoding="utf-8")
        blocks = re.split(r"\n(?=### \d+\. )", text)
        found = False
        for index, block in enumerate(blocks):
            match = re.match(r"### \d+\. \[([^]]+)] (.+)", block.strip())
            if not match:
                continue
            found = True
            tag, title = match.groups()
            summary_match = re.search(r"^- 摘要：(.*)$", block, re.MULTILINE)
            source_match = re.search(r"^- 来源：(.*)$", block, re.MULTILINE)
            time_match = re.search(r"^- 时间：(.*)$", block, re.MULTILINE)
            article = {
                "title": title,
                "summary": summary_match.group(1) if summary_match else "",
                "source": source_match.group(1) if source_match else "",
                "publish_time": time_match.group(1) if time_match else directory.name,
                "event_type": tag,
                "source_rating": "C",
            }
            records.append(_article_record(article, "digest", f"{digest.name}:{directory.name}:{index + 1}"))
        if found:
            coverage_days.add(directory.name[:10])
    if records:
        qa_warn(qa, "digest_fallback", "SQLite 和看板结构化数据不足，已使用 digest.txt 兼容回退")
    return records, coverage_days


def load_monitor_records(runtime: Path, month: str, qa: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    db_path = runtime / "intelligence" / "healthcare_intelligence.sqlite3"
    sqlite_records, sqlite_days = _load_sqlite(db_path, month, qa)
    dashboard_records, dashboard_days, failure_count = _load_dashboards(runtime, month, qa)
    combined = dedupe_records([*sqlite_records, *dashboard_records])
    coverage_days = sqlite_days | dashboard_days
    if not combined:
        digest_records, digest_days = _load_digest_fallback(runtime, month, qa)
        combined = dedupe_records(digest_records)
        coverage_days |= digest_days
    if not combined:
        qa_error(qa, "monitor_data_missing", "报告月份没有可用的监控数据")
    metrics = {
        "database_found": db_path.is_file(),
        "coverage_days": sorted(coverage_days),
        "coverage_day_count": len(coverage_days),
        "source_failure_count": failure_count,
    }
    return combined, metrics


def _match_correction(correction: dict[str, Any], deals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    event_id = clean_text(correction.get("match_event_id"))
    if event_id:
        return [deal for deal in deals if clean_text(deal.get("record_id")) == event_id]
    match_url = clean_text(correction.get("match_source_url")).casefold().rstrip("/")
    if match_url:
        return [deal for deal in deals if any(clean_text(source.get("url")).casefold().rstrip("/") == match_url for source in deal.get("sources") or [])]
    event_date = extract_date(correction.get("event_date"))
    company = re.sub(r"\W+", "", clean_text(correction.get("company")).casefold())
    deal_type = clean_text(correction.get("deal_type"))
    candidates = deals
    if event_date:
        candidates = [deal for deal in candidates if _record_date(deal) == event_date]
    if deal_type:
        candidates = [deal for deal in candidates if deal_type in clean_text(deal.get("deal_type")) or deal_type in clean_text(deal.get("title"))]
    if company:
        candidates = [
            deal
            for deal in candidates
            if company in re.sub(r"\W+", "", (clean_text(deal.get("company")) + clean_text(deal.get("title"))).casefold())
        ]
    return candidates


def apply_deal_corrections(
    deals: list[dict[str, Any]], corrections: list[dict[str, Any]], qa: dict[str, Any]
) -> list[dict[str, Any]]:
    editable = [dict(deal) for deal in deals]
    applied = 0
    correction_fields = {
        "company",
        "deal_type",
        "financing_round",
        "amount_text",
        "amount_value_mn",
        "currency",
        "investors",
        "counterparties",
        "asset",
        "upfront_value_mn",
        "milestone_value_mn",
    }
    for correction in corrections:
        if clean_text(correction.get("review_status")) != "approved":
            qa_warn(
                qa,
                "deal_correction_not_approved",
                f"deal_corrections 第 {correction.get('_excel_row')} 行未批准，未自动覆盖",
                row=correction.get("_excel_row"),
            )
            continue
        correction_rating = clean_text(correction.get("source_rating")).upper()
        correction_evidence = clean_text(correction.get("evidence_status"))
        correction_url = clean_text(correction.get("source_url"))
        correction_issues = []
        if not is_http_url(correction_url):
            correction_issues.append("缺少有效 HTTP(S) 原文链接")
        if correction_rating not in {"A", "B"}:
            correction_issues.append("来源等级必须为 A 或 B")
        if correction_evidence not in {"primary", "secondary", "corroborated"}:
            correction_issues.append("证据状态不得为空、无效或 unverified")
        if correction_issues:
            qa_error(
                qa,
                "approved_deal_correction_invalid",
                f"deal_corrections 第 {correction.get('_excel_row')} 行已批准但不满足发布条件：{'；'.join(correction_issues)}",
                row=correction.get("_excel_row"),
                reasons=correction_issues,
            )
            continue
        matches = _match_correction(correction, editable)
        row = correction.get("_excel_row")
        if len(matches) != 1:
            qa_error(
                qa,
                "approved_deal_correction_unresolved",
                f"deal_corrections 第 {row} 行已批准但匹配到 {len(matches)} 条交易，无法形成唯一发布事实",
                row=row,
                match_count=len(matches),
            )
            continue
        target = matches[0]
        for field in correction_fields:
            value = correction.get(field)
            if value not in (None, ""):
                target[field] = value
        corrected_amount_text = clean_text(correction.get("amount_text"))
        if corrected_amount_text and correction.get("amount_value_mn") is None:
            amount_value, parsed_currency = extract_amount(corrected_amount_text)
            target["amount_value_mn"] = amount_value
            if parsed_currency and not clean_text(correction.get("currency")):
                target["currency"] = parsed_currency
        corrected_deal_type = clean_text(correction.get("deal_type"))
        if corrected_deal_type and "投融资" not in corrected_deal_type and not clean_text(correction.get("financing_round")):
            target["financing_round"] = ""
        source_url = clean_text(correction.get("source_url"))
        if source_url:
            target.setdefault("sources", []).insert(
                0,
                {
                    "name": clean_text(correction.get("source_name")),
                    "url": source_url,
                    "rating": clean_text(correction.get("source_rating")) or "A",
                    "evidence_status": clean_text(correction.get("evidence_status")) or "primary",
                },
            )
            target["source_rating"] = correction_rating
            target["evidence_status"] = correction_evidence
        target["review_status"] = clean_text(correction.get("review_status")) or target.get("review_status")
        target["correction_ref"] = f"deal_corrections!{row}"
        applied += 1
    qa["metrics"]["deal_corrections_applied"] = applied
    qa["metrics"]["deal_corrections_total"] = len(corrections)
    return editable


def publication_issues(record: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    if not _record_date(record):
        issues.append("缺少事件日期")
    if not clean_text(record.get("title")):
        issues.append("缺少标题")
    if record.get("record_type") == "deal" and not clean_text(record.get("deal_type")):
        issues.append("缺少交易类型")
    if clean_text(record.get("evidence_status")) not in {"primary", "secondary", "corroborated"}:
        issues.append("记录证据仍为 unverified 或无效状态")

    sources = record.get("sources") or []
    publishable_sources = [
        source
        for source in sources
        if is_http_url(source.get("url"))
        and clean_text(source.get("rating")).upper() in {"A", "B"}
        and clean_text(source.get("evidence_status")) in {"primary", "secondary", "corroborated"}
    ]
    if not publishable_sources:
        issues.append("缺少 A/B 级、非 unverified 的有效 HTTP(S) 原文链接")
    return issues


def apply_publication_gate(records: list[dict[str, Any]], qa: dict[str, Any]) -> list[dict[str, Any]]:
    published: list[dict[str, Any]] = []
    excluded = 0
    blocked = 0
    for record in records:
        if clean_text(record.get("review_status")) != "approved":
            excluded += 1
            continue
        issues = publication_issues(record)
        if issues:
            blocked += 1
            qa_error(
                qa,
                "approved_monitor_record_invalid",
                f"monitor 记录 {clean_text(record.get('record_id')) or '未知 ID'} 已批准但不满足发布条件：{'；'.join(issues)}",
                record_id=clean_text(record.get("record_id")),
                reasons=issues,
            )
            continue
        published.append(record)
    update_publication_gate(
        qa,
        "monitor",
        candidates=len(records),
        published=len(published),
        excluded=excluded,
        blocked=blocked,
    )
    if excluded:
        qa_warn(
            qa,
            "monitor_candidates_excluded",
            f"monitor 中 {excluded} 条未批准候选已排除，不会进入正文或附录",
            count=excluded,
        )
    return published


def assert_model_publication_gate(records_by_type: dict[str, list[dict[str, Any]]]) -> None:
    violations: list[str] = []
    for records in records_by_type.values():
        for record in records:
            record_id = clean_text(record.get("record_id")) or "未知 ID"
            if clean_text(record.get("review_status")) != "approved":
                violations.append(f"{record_id}: 未批准")
                continue
            issues = publication_issues(record)
            if issues:
                violations.append(f"{record_id}: {'；'.join(issues)}")
    if violations:
        preview = "；".join(violations[:10])
        if len(violations) > 10:
            preview += f"；另有 {len(violations) - 10} 条"
        raise MonthlyReportError(f"报告模型包含未通过发布门槛的记录：{preview}")


def _amounts_by_currency(deals: Iterable[dict[str, Any]]) -> dict[str, float]:
    totals: dict[str, float] = defaultdict(float)
    for deal in deals:
        value = safe_float(deal.get("amount_value_mn"))
        currency = clean_text(deal.get("currency")).upper()
        if value is None and deal.get("amount_text"):
            value, parsed_currency = extract_amount(deal.get("amount_text"))
            currency = currency or parsed_currency
        if value is not None and currency:
            totals[currency] += value
    return {currency: round(value, 2) for currency, value in sorted(totals.items())}


def compute_stats(records: dict[str, list[dict[str, Any]]], monitor_metrics: dict[str, Any]) -> dict[str, Any]:
    deals = records.get("deal", [])
    disclosed = [
        deal
        for deal in deals
        if (
            safe_float(deal.get("amount_value_mn")) is not None
            or bool(clean_text(deal.get("amount_text")))
        )
        and not re.search(r"未披露|不予披露|保密|undisclosed", clean_text(deal.get("amount_text")), re.IGNORECASE)
    ]
    sector_counts = Counter(normalize_sector(deal.get("level_1_category")) for deal in deals)
    type_counts = Counter(clean_text(deal.get("deal_type")) or "未分类交易" for deal in deals)
    stats = {
        "monitor_article_count": len(records.get("industry_news", [])),
        "deal_count": len(deals),
        "deal_amount_disclosed_count": len(disclosed),
        "deal_amount_disclosure_rate": round(len(disclosed) / len(deals), 4) if deals else 0,
        "deal_amounts_mn_by_currency": _amounts_by_currency(deals),
        "deals_by_sector": dict(sorted(sector_counts.items(), key=lambda item: (-item[1], item[0]))),
        "deals_by_type": dict(sorted(type_counts.items(), key=lambda item: (-item[1], item[0]))),
        "regulatory_count": len(records.get("regulatory", [])),
        "clinical_count": len(records.get("clinical", [])),
        "capital_market_count": len(records.get("capital_market", [])),
        "policy_count": len(records.get("policy", [])),
        "calendar_count": len(records.get("calendar", [])),
        "coverage_day_count": monitor_metrics.get("coverage_day_count", 0),
    }
    return stats


def _compact_llm_context(bundle: dict[str, Any], limit: int = 18) -> str:
    compact: dict[str, Any] = {"report_month": bundle["report_month"], "stats": bundle["stats"], "records": {}}
    for record_type, rows in bundle["records"].items():
        compact["records"][record_type] = [
            {
                key: row.get(key)
                for key in (
                    "record_id",
                    "event_date",
                    "expected_date",
                    "title",
                    "company",
                    "deal_type",
                    "amount_text",
                    "product_name",
                    "trial_id",
                    "decision",
                    "data_highlight",
                    "impact_summary",
                )
                if row.get(key) not in (None, "")
            }
            for row in rows[:limit]
        ]
    return json.dumps(compact, ensure_ascii=False)


def default_analysis(bundle: dict[str, Any]) -> dict[str, Any]:
    stats = bundle["stats"]
    rate = stats["deal_amount_disclosure_rate"] * 100
    return {
        "mode": "fallback",
        "executive_summary": (
            f"本月监控数据识别一级市场及 BD/并购事件 {stats['deal_count']} 起，"
            f"其中 {stats['deal_amount_disclosed_count']} 起披露金额（披露率 {rate:.0f}%）。"
            f"补充包收录监管事件 {stats['regulatory_count']} 起、临床事件 {stats['clinical_count']} 起、"
            f"资本市场事件 {stats['capital_market_count']} 起。"
        ),
        "regulatory_clinical_observation": "LLM 未配置或不可用；请基于事实表格补充监管与临床影响分析，每项判断标注支持它的 record_id。",
        "deal_observation": "LLM 未配置或不可用；请基于交易数量、金额披露和赛道分布补充投资观察，每项判断标注支持它的 record_id。",
        "capital_market_observation": "LLM 未配置或不可用；请结合行情与资本事件补充市场观察，每项判断标注支持它的 record_id。",
        "policy_observation": "LLM 未配置或不可用；请基于政策原文补充影响分析，每项判断标注支持它的 record_id。",
        "investment_observations": [
            {
                "title": "分析待补充",
                "conclusion": "事实数据已生成，需人工完成跨事件判断并标注支持 record_id。",
                "next_month": "按下月日历逐项跟踪。",
                "supporting_record_ids": [],
            }
        ],
    }


ANALYSIS_SYSTEM_PROMPT = """你是医疗健康行业投研分析师。任务：基于用户提供的 JSON 事实，生成月报的 6 段分析。

## 输入
用户消息是 JSON，包含 report_month、stats 和 records（每条记录有 record_id、event_date、title、company 等字段）。

## 输出格式
返回纯 JSON，字段：
- _patterns: 3-5 个对象，每个 {pattern, supporting_record_ids}，先列出本月关键模式（内部思考用，会被丢弃）
- executive_summary: 200-300 字执行摘要
- regulatory_clinical_observation: 监管与临床影响分析
- deal_observation: 交易与融资观察
- capital_market_observation: 资本市场观察
- policy_observation: 政策影响分析
- investment_observations: 3-5 个对象，每个 {title, conclusion, next_month, supporting_record_ids}

## 写作口径决策表（必须遵守）

监管动作：
- 申报 → "已申报（未获批）"
- 受理 → "获受理（未获批）"
- 优先审评 → "纳入优先审评（未获批）"
- 批准 → "获批"
- 附条件批准 → "附条件获批（注明条件）"
- 撤回 → "撤回"
- 拒绝 → "未获批"

临床试验：
- 注册/招募中 → "已注册"/"招募中"，禁用"阳性""达到终点"
- 数据读出 → "披露数据（注明数值）"
- 达到终点 → "达到主要终点（注明数值）"
- 未达到 → "未达到主要终点"

金额：
- 保留原文口径；"最高可达" → "潜在最高 X"；"超过" → "超过 X"
- 首付款 + 里程碑分别表述，不合并为"交易总额"
- 估值 ≠ 融资额；未披露 → "金额未披露"
- 不跨币种合计

政策：
- 征求意见 → "发布征求意见稿"
- 形式审查 → "进入形式审查"
- 正式发布 → "正式发布"
- 生效 → "正式生效"
- 试点 → "试点（注明范围）"

资本市场：
- 缺完整行情 → "本月行情未接入"，禁用具体涨跌幅
- 申报/发行中 → 注明状态，禁用"上市"

## 约束
1. 只依据 JSON 事实，不得补充外部事实或猜测缺失字段
2. 每项判断必须标注支持它的 record_id（写入 supporting_record_ids）
3. 无原文链接的事实不得作为结论依据
4. 中文写作，审慎、简洁、数据锚定
5. 不自动标记 corroborated；只有明确独立来源才用
6. 先在 _patterns 列出 3-5 个关键模式（每个标注 supporting_record_ids），再基于模式写其他字段

## 好示例（节选）
输入：{"report_month":"2026-07","stats":{"deal_count":3,"deal_amount_disclosed_count":2},"records":{"deal":[{"record_id":"deal_001","company":"示例生物","deal_type":"A 轮","amount_text":"约 8000 万美元","title":"示例生物完成 A 轮"}]}}
输出：
{
  "_patterns": [
    {"pattern": "本月创新药融资以 A 轮为主，金额披露率 67%", "supporting_record_ids": ["deal_001","deal_002"]}
  ],
  "executive_summary": "本月监控识别一级市场事件 3 起，2 起披露金额（披露率 67%）。创新药赛道占主导，A 轮为主（deal_001、deal_002）。",
  "regulatory_clinical_observation": "本月无新增 NDA 批准；deal_001 完成 A 轮融资，资金主要用于推进核心管线。",
  "deal_observation": "创新药融资活跃，披露率 67% 高于上半年均值（deal_001、deal_002）。",
  "capital_market_observation": "本月行情未接入，无法计算板块涨跌幅。",
  "policy_observation": "本月无重大政策事件。",
  "investment_observations": [
    {"title":"创新药 A 轮持续","conclusion":"本月 A 轮占交易主体，金额披露率 67%","next_month":"跟踪 deal_001 后续临床进展","supporting_record_ids":["deal_001","deal_002"]}
  ]
}

## 坏示例（禁止）
- "本月有 5 起获批" —— 但 JSON 里只有 NDA 受理，这是把受理写成获批
- "交易总额 1.5 亿美元" —— 把首付款+里程碑合并写成已支付
- "板块上涨 5%" —— 但 JSON 里无行情数据，这是编造
- executive_summary 不引用任何 record_id —— 无法追溯

先在 _patterns 里列出本月 3-5 个关键模式（每个标注 supporting_record_ids），再基于模式写其他字段。"""


def generate_analysis(bundle: dict[str, Any], runtime: Path, no_llm: bool, qa: dict[str, Any]) -> dict[str, Any]:
    fallback = default_analysis(bundle)
    if no_llm:
        qa_warn(qa, "llm_disabled", "已禁用 LLM，分析段落使用可审阅占位内容")
        return fallback
    try:
        import sys

        repo_root = SKILL_ROOT.parents[1]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))
        from healthcare_assistant.backend.config import load_env
        from healthcare_assistant.backend.llm import LLMConfig, chat_complete

        llm = LLMConfig.from_env(load_env(runtime / ".env"))
        if not llm.configured:
            qa_warn(qa, "llm_unconfigured", "LLM 未配置，分析段落使用可审阅占位内容")
            return fallback
        response = chat_complete(
            llm,
            [
                {"role": "system", "content": ANALYSIS_SYSTEM_PROMPT},
                {"role": "user", "content": _compact_llm_context(bundle)},
            ],
            temperature=0.1,
            timeout=300,
        )
        match = re.search(r"\{[\s\S]*\}", response)
        parsed = json.loads(match.group(0) if match else response)
        required = {"executive_summary", "regulatory_clinical_observation", "deal_observation",
                    "capital_market_observation", "policy_observation", "investment_observations"}
        if not isinstance(parsed, dict) or not required.issubset(parsed):
            raise ValueError("LLM 返回字段不完整")
        parsed.pop("_patterns", None)
        parsed["mode"] = "llm"
        for obs in parsed.get("investment_observations", []):
            obs.setdefault("supporting_record_ids", [])
        return parsed
    except Exception as exc:  # network and provider failures must degrade safely
        qa_warn(qa, "llm_failed", f"LLM 分析失败，已降级：{exc}")
        return fallback


def load_selection(path: Path | None, month: str, qa: dict[str, Any]) -> dict[str, Any]:
    """读取 selection.yaml：月报事实层的唯一人工/Agent 选择输入。"""
    if path is None:
        qa_warn(qa, "selection_not_provided", "未提供 selection.yaml，月报事实层为空（仅统计与限制说明）")
        return {"metadata": {}, "deal_refs": [], "records": defaultdict(list)}
    if not path.is_file():
        qa_error(qa, "selection_missing", f"selection.yaml 不存在：{path}")
        return {"metadata": {}, "deal_refs": [], "records": defaultdict(list)}
    try:
        import yaml
    except ImportError:
        qa_error(qa, "selection_yaml_dependency", "缺少 PyYAML；安装：pip install pyyaml")
        return {"metadata": {}, "deal_refs": [], "records": defaultdict(list)}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        qa_error(qa, "selection_invalid", f"无法解析 selection.yaml：{exc}")
        return {"metadata": {}, "deal_refs": [], "records": defaultdict(list)}
    if not isinstance(data, dict):
        qa_error(qa, "selection_invalid", "selection.yaml 顶层必须是映射")
        return {"metadata": {}, "deal_refs": [], "records": defaultdict(list)}
    selection_month = clean_text(data.get("month"))
    if selection_month and selection_month != month:
        qa_error(qa, "selection_month_mismatch", f"selection.yaml.month={selection_month} 与命令月份 {month} 不一致")
    selected = data.get("selected") or []
    deal_refs: list[dict[str, Any]] = []
    records: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for index, entry in enumerate(selected, 1):
        if not isinstance(entry, dict):
            qa_warn(qa, "selection_entry_invalid", f"selection.yaml 第 {index} 项不是映射，已忽略")
            continue
        if clean_text(entry.get("event_id")):
            deal_refs.append(entry)
            continue
        record_type = clean_text(entry.get("record_type"))
        sheet = RECORD_TYPE_TO_SHEET.get(record_type)
        if not sheet:
            qa_error(
                qa,
                "selection_record_type_invalid",
                f"selection.yaml 第 {index} 项 record_type 无效：{record_type or '空'}",
                row=index,
            )
            continue
        row = {**entry, "review_status": clean_text(entry.get("review_status")) or "approved"}
        normalized = _normalize_supplement_record(sheet, row, month, path, qa)
        if normalized:
            records[normalized["record_type"]].append(normalized)
    metadata = {clean_text(key): clean_text(value) for key, value in (data.get("metadata") or {}).items()}
    return {"metadata": metadata, "deal_refs": deal_refs, "records": records}


def apply_selection(
    monitor_records: list[dict[str, Any]],
    selection: dict[str, Any],
    qa: dict[str, Any],
) -> dict[str, list[dict[str, Any]]]:
    """只保留 selection.yaml 明确选中的监控事件，并应用清洗字段。"""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    monitor_index = {record["record_id"]: record for record in monitor_records if record.get("record_id")}
    selected_ids: set[str] = set()
    for index, ref in enumerate(selection.get("deal_refs", []), 1):
        event_id = clean_text(ref.get("event_id"))
        original = monitor_index.get(event_id)
        if original is None:
            qa_warn(
                qa,
                "selection_event_not_found",
                f"selection.yaml 引用了监控数据中不存在的事件：{event_id}",
                row=index,
            )
            continue
        target = dict(original)
        for field in SELECTION_OVERRIDE_FIELDS:
            value = ref.get(field)
            if value not in (None, ""):
                target[field] = value
        source_rating = clean_text(ref.get("source_rating")).upper()
        source_evidence = clean_text(ref.get("evidence_status"))
        source_url = clean_text(ref.get("source_url"))
        source_name = clean_text(ref.get("source_name"))
        if source_url and source_name:
            target.setdefault("sources", []).insert(
                0,
                {
                    "name": source_name,
                    "url": source_url,
                    "rating": source_rating or "B",
                    "evidence_status": source_evidence or "secondary",
                },
            )
            target["source_rating"] = source_rating or "B"
            target["evidence_status"] = source_evidence or "secondary"
        elif source_rating:
            for source in target.get("sources") or []:
                if not source_url or source.get("url") == source_url:
                    source["rating"] = source_rating
                    if source_evidence:
                        source["evidence_status"] = source_evidence
            target["source_rating"] = source_rating
            if source_evidence:
                target["evidence_status"] = source_evidence
        if clean_text(ref.get("amount_text")) and ref.get("amount_value_mn") is None:
            amount_value, parsed_currency = extract_amount(clean_text(ref.get("amount_text")))
            target["amount_value_mn"] = amount_value
            if parsed_currency and not clean_text(ref.get("currency")):
                target["currency"] = parsed_currency
        target["review_status"] = "approved"
        target["selection_ref"] = f"selection.yaml#{index}"
        grouped[target["record_type"]].append(target)
        selected_ids.add(event_id)
    for record_type, rows in selection.get("records", {}).items():
        grouped[record_type].extend(rows)
    published_monitor = sum(len(grouped[key]) for key in ("deal", "industry_news"))
    excluded = sum(1 for record in monitor_records if record.get("record_id") and record["record_id"] not in selected_ids)
    update_publication_gate(
        qa,
        "selection",
        candidates=len(monitor_records),
        published=published_monitor,
        excluded=excluded,
        blocked=0,
    )
    if excluded:
        qa_warn(
            qa,
            "monitor_candidates_excluded",
            f"监控数据中 {excluded} 条未选入 selection.yaml 的事件已排除，不会进入月报",
            count=excluded,
        )
    return grouped


def build_bundle(
    month: str,
    runtime: Path,
    selection_path: Path | None,
    qa: dict[str, Any],
) -> dict[str, Any]:
    parse_month(month)
    monitor_records, monitor_metrics = load_monitor_records(runtime, month, qa)
    selection = load_selection(selection_path, month, qa)
    grouped = apply_selection(monitor_records, selection, qa)
    for record_type in ("deal", "industry_news", "regulatory", "clinical", "capital_market", "policy", "calendar"):
        grouped[record_type] = dedupe_records(grouped.get(record_type, []))
        grouped[record_type].sort(key=lambda row: (_record_date(row), clean_text(row.get("title"))), reverse=True)
    stats = compute_stats(grouped, monitor_metrics)
    qa["metrics"].update(stats)
    qa["metrics"].update(monitor_metrics)
    expected_days = calendar.monthrange(*[int(part) for part in month.split("-")])[1]
    coverage_rate = monitor_metrics.get("coverage_day_count", 0) / expected_days
    qa["metrics"]["monitor_coverage_rate"] = round(coverage_rate, 4)
    if coverage_rate < 0.5:
        qa_warn(qa, "monitor_coverage_low", f"监控数据覆盖率仅 {coverage_rate:.0%}")
    if stats["deal_count"] and stats["deal_amount_disclosure_rate"] < 0.5:
        qa_warn(qa, "deal_amount_coverage_low", "交易金额披露率低于 50%")
    trial_ids = sum(bool(clean_text(row.get("trial_id"))) for row in grouped["clinical"])
    qa["metrics"]["clinical_trial_id_rate"] = round(trial_ids / len(grouped["clinical"]), 4) if grouped["clinical"] else 0
    sources: dict[str, dict[str, Any]] = {}
    for rows in grouped.values():
        for record in rows:
            for source in record.get("sources") or []:
                url = clean_text(source.get("url"))
                key = url or clean_text(source.get("name"))
                if key:
                    sources[key] = source
    return {
        "schema_version": SCHEMA_VERSION,
        "report_month": month,
        "generated_at": dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds"),
        "metadata": selection["metadata"],
        "coverage": monitor_metrics,
        "records": dict(grouped),
        "sources": list(sources.values()),
        "stats": stats,
        "warnings": qa["warnings"],
    }


def build_report_model(bundle: dict[str, Any], analysis: dict[str, Any], qa: dict[str, Any]) -> dict[str, Any]:
    month = bundle["report_month"]
    year, mon = month.split("-")
    return {
        "schema_version": SCHEMA_VERSION,
        "report_month": month,
        "month_label": f"{year} 年 {int(mon)} 月",
        "title": f"{year} 年 {int(mon)} 月医疗健康行业月报",
        "generated_at": bundle["generated_at"],
        "metadata": bundle["metadata"],
        "stats": bundle["stats"],
        "records": bundle["records"],
        "sources": bundle["sources"],
        "analysis": analysis,
        "qa_summary": {
            "status": finalize_qa(qa)["status"],
            "warning_count": len(qa["warnings"]),
            "error_count": len(qa["errors"]),
        },
    }


def md_escape(value: Any) -> str:
    return clean_text(value).replace("|", "\\|").replace("\n", " ")


def md_source(record: dict[str, Any]) -> str:
    """Render source link for a record. Prefers first publishable source (A/B rating, valid HTTP(S) URL).
    Falls back to first source with valid HTTP(S) URL. Returns escaped name with URL or raises if no valid link."""
    sources = record.get("sources") or []
    publishable = [
        source for source in sources
        if isinstance(source, dict)
        and is_http_url(source.get("url"))
        and clean_text(source.get("rating")).upper() in {"A", "B"}
        and clean_text(source.get("evidence_status")) in {"primary", "secondary", "corroborated"}
    ]
    candidate = publishable[0] if publishable else next(
        (source for source in sources if isinstance(source, dict) and is_http_url(source.get("url"))),
        None,
    )
    if candidate is None:
        record_id = clean_text(record.get("record_id")) or "未知 ID"
        raise MonthlyReportError(f"记录 {record_id} 缺少有效 HTTP(S) 原文链接，无法渲染来源列")
    name = md_escape(clean_text(candidate.get("name")) or "来源")
    url = clean_text(candidate.get("url"))
    return f"[{name}]({url})"


def md_table(headers: list[str], rows: list[list[Any]]) -> str:
    if not rows:
        return "_本月暂无已录入记录。_"
    output = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    output.extend("| " + " | ".join(md_escape(cell) for cell in row) + " |" for row in rows)
    return "\n".join(output)


def _amount_display(record: dict[str, Any]) -> str:
    if clean_text(record.get("amount_text")):
        return clean_text(record.get("amount_text"))
    value = safe_float(record.get("amount_value_mn"))
    currency = clean_text(record.get("currency"))
    return f"{value:g} 百万 {currency}" if value is not None else "未披露"


def render_markdown(model: dict[str, Any]) -> str:
    records = model["records"]
    assert_model_publication_gate(records)
    stats = model["stats"]
    analysis = model["analysis"]
    disclosure = stats["deal_amount_disclosure_rate"] * 100
    lines = [
        f"# {model['title']}",
        "",
        f"> 数据截止：{md_escape(model['metadata'].get('data_as_of') or model['generated_at'][:10])}",
        f"> 作者：{md_escape(model['metadata'].get('author') or '医疗健康行业情报系统')}",
        f"> QA：{model['qa_summary']['status']}（{model['qa_summary']['warning_count']} 条警告）",
        "",
        "> 仅供信息研究，不构成投资建议。",
        "",
        "## 执行摘要",
        "",
        analysis["executive_summary"],
        "",
        f"- 一级市场及 BD/并购事件：**{stats['deal_count']}** 起",
        f"- 交易金额披露率：**{disclosure:.0f}%**",
        f"- 监管 / 临床事件：**{stats['regulatory_count']} / {stats['clinical_count']}** 起",
        f"- 资本市场 / 政策事件：**{stats['capital_market_count']} / {stats['policy_count']}** 起",
        "",
        "## 1、监管审批与临床进展",
        "",
        "### 1.1、监管审批",
        "",
        analysis["regulatory_clinical_observation"],
        "",
        md_table(
            ["日期", "公司", "产品", "适应症", "监管机构", "决定", "来源"],
            [
                [row.get("event_date"), row.get("company"), row.get("product_name"), row.get("indication"), row.get("regulator"), row.get("decision"), md_source(row)]
                for row in records.get("regulatory", [])
            ],
        ),
        "",
        "### 1.2、关键临床进展",
        "",
        md_table(
            ["日期", "公司/申办方", "资产", "试验编号", "阶段", "状态/数据", "来源"],
            [
                [row.get("event_date"), row.get("company") or row.get("sponsor"), row.get("product_name"), row.get("trial_id"), row.get("clinical_phase"), row.get("data_highlight") or row.get("recruitment_status"), md_source(row)]
                for row in records.get("clinical", [])
            ],
        ),
        "",
        "## 2、一级市场投融资、BD 与并购",
        "",
        analysis["deal_observation"],
        "",
        "### 2.1、赛道分布",
        "",
        md_table(["赛道", "事件数"], [[sector, count] for sector, count in stats["deals_by_sector"].items()]),
        "",
        "### 2.2、交易事件",
        "",
        md_table(
            ["日期", "公司", "类型", "轮次/资产", "金额", "交易方/投资方", "赛道", "来源"],
            [
                [row.get("event_date"), row.get("company") or row.get("title"), row.get("deal_type"), row.get("financing_round") or row.get("asset"), _amount_display(row), row.get("investors") or row.get("counterparties"), normalize_sector(row.get("level_1_category")), md_source(row)]
                for row in records.get("deal", [])
            ],
        ),
        "",
        "## 3、二级市场与资本市场事件",
        "",
        analysis["capital_market_observation"],
        "",
        md_table(
            ["日期", "公司", "市场/代码", "事件", "本月进展", "月涨跌幅", "来源"],
            [
                [row.get("event_date"), row.get("company"), " / ".join(filter(None, [row.get("market"), row.get("ticker")])), row.get("event_type"), row.get("progress") or row.get("title"), f"{row.get('monthly_return_pct')}%" if row.get("monthly_return_pct") else "—", md_source(row)]
                for row in records.get("capital_market", [])
            ],
        ),
        "",
        "## 4、政策与行业主要动态",
        "",
        analysis["policy_observation"],
        "",
        "### 4.1、政策事件",
        "",
        md_table(
            ["日期", "发布机构", "政策", "适用范围", "影响摘要", "来源"],
            [[row.get("event_date"), row.get("issuer"), row.get("title"), row.get("scope"), row.get("impact_summary"), md_source(row)] for row in records.get("policy", [])],
        ),
        "",
        "### 4.2、重点行业新闻",
        "",
    ]
    news = records.get("industry_news", [])[:12]
    if news:
        for index, row in enumerate(news, 1):
            lines.extend([f"{index}. **{md_escape(row.get('title'))}**：{md_escape(row.get('summary'))}（{md_source(row)}）", ""])
    else:
        lines.extend(["_本月暂无已录入行业新闻。_", ""])
    lines.extend(["## 5、投资观察与下月日历", ""])
    observations = analysis.get("investment_observations") or []
    lines.append(
        md_table(
            ["观察方向", "本月结论", "下月跟踪重点"],
            [[row.get("title"), row.get("conclusion"), row.get("next_month")] for row in observations],
        )
    )
    lines.extend(
        [
            "",
            "### 5.1、下月日历",
            "",
            md_table(
                ["预计日期", "类型", "公司/资产", "催化事件", "来源"],
                [[row.get("expected_date"), row.get("event_type"), row.get("company") or row.get("asset"), row.get("catalyst") or row.get("title"), md_source(row)] for row in records.get("calendar", [])],
            ),
            "",
            "## 附录：数据口径与来源",
            "",
            "### 数据口径",
            "",
            f"- 监控数据覆盖：{stats['coverage_day_count']} 天",
            f"- 行业新闻记录：{stats['monitor_article_count']} 条",
            f"- 唯一来源：{len(model['sources'])} 个",
            "- 一级市场、BD 与并购复用 monitor-healthcare-intelligence 的采集和分类结果。",
            "- 监管、临床、资本市场、政策和日历来自人工或 Agent 整理的 Excel 补充包。",
            "- 不同币种金额不合并比较；金额统计按原币种分别保留。",
            "",
            "### 来源索引",
            "",
        ]
    )
    sources = model.get("sources") or []
    if sources:
        for index, source in enumerate(sources, 1):
            name = clean_text(source.get("name")) or "未命名来源"
            url = clean_text(source.get("url"))
            rating = clean_text(source.get("rating")).upper()
            rating_tag = f"（{rating} 级）" if rating in VALID_RATINGS else ""
            if is_http_url(url):
                lines.append(f"{index}. [{md_escape(name)}]({url}){rating_tag}")
            else:
                lines.append(f"{index}. {md_escape(name)}（无有效链接）{rating_tag}")
    else:
        lines.append("_本月无已索引来源。_")
    lines.append("")
    return "\n".join(lines)


def h(value: Any) -> str:
    return html.escape(clean_text(value), quote=True)


def html_source(record: dict[str, Any]) -> str:
    name, url = _source_link(record)
    label = h(name or "来源")
    if is_http_url(url):
        return f'<a href="{h(url)}" target="_blank" rel="noopener noreferrer">{label}</a>'
    return label or "—"


def _record_selection_key(record: dict[str, Any]) -> tuple[Any, ...]:
    sources = record.get("sources") or []
    ratings = [clean_text(record.get("source_rating")).upper()] + [
        clean_text(source.get("rating")).upper() for source in sources
    ]
    evidence = [clean_text(record.get("evidence_status"))] + [
        clean_text(source.get("evidence_status")) for source in sources
    ]
    rating_rank = min(({"A": 0, "B": 1, "C": 2}.get(value, 3) for value in ratings), default=3)
    evidence_rank = min(
        ({"corroborated": 0, "primary": 1, "secondary": 2, "unverified": 3}.get(value, 4) for value in evidence),
        default=4,
    )
    ignored = {"sources", "origin_ref", "origin_type", "raw_json"}
    completeness = sum(bool(clean_text(value)) for key, value in record.items() if key not in ignored)
    date_number = int((_record_date(record) or "0000-00-00").replace("-", ""))
    return (
        rating_rank,
        evidence_rank,
        -len([source for source in sources if is_http_url(source.get("url"))]),
        -completeness,
        -date_number,
        clean_text(record.get("record_id")),
    )


def split_body_records(records: list[dict[str, Any]], limit: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Select a deterministic evidence-led body subset and preserve every overflow record."""
    ranked = sorted(records, key=_record_selection_key)
    body = _sort_fact_records(ranked[:limit])
    overflow = _sort_fact_records(ranked[limit:])
    return body, overflow


def _short_text(value: Any, limit: int = 180) -> str:
    text = clean_text(value)
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _replace_inner(text: str, pattern: str, index: int, replacement: str, label: str) -> str:
    matches = list(re.finditer(pattern, text, re.DOTALL))
    if index >= len(matches):
        raise MonthlyReportError(f"光大模板缺少映射锚点：{label} #{index + 1}")
    match = matches[index]
    return text[: match.start(2)] + replacement + text[match.end(2) :]


def _replace_table(page: str, index: int, headers: list[str], rows_html: str) -> str:
    pattern = re.compile(
        r'(<table class="report-table">.*?<thead>)(.*?)(</thead>\s*<tbody>)(.*?)(</tbody>\s*</table>)',
        re.DOTALL,
    )
    matches = list(pattern.finditer(page))
    if index >= len(matches):
        raise MonthlyReportError(f"光大模板第 {index + 1} 个表格不存在")
    match = matches[index]
    head = "<tr>" + "".join(f"<th>{h(header)}</th>" for header in headers) + "</tr>"
    return page[: match.start(2)] + head + page[match.end(2) : match.start(4)] + rows_html + page[match.end(4) :]


def _everbright_record_rows(
    records: list[dict[str, Any]],
    cell_builder: Callable[[dict[str, Any]], list[Any]],
    column_count: int,
) -> str:
    if not records:
        return f'<tr><td class="center editable" colspan="{column_count}">本月暂无已录入记录</td></tr>'
    output: list[str] = []
    for index, record in enumerate(records, 1):
        cells = [index, *cell_builder(record)]
        if len(cells) != column_count:
            raise MonthlyReportError(f"光大模板表格列数不匹配：期望 {column_count}，实际 {len(cells)}")
        rendered_cells = []
        for cell_index, cell in enumerate(cells):
            value = cell.get("html", "") if isinstance(cell, dict) else h(cell) or "—"
            classes = "center editable" if cell_index in {0, 1, column_count - 1} else "editable"
            rendered_cells.append(f'<td class="{classes}">{value}</td>')
        output.append(
            f'<tr data-record-id="{h(record.get("record_id"))}">' + "".join(rendered_cells) + "</tr>"
        )
    return "\n      ".join(output)


def _everbright_plain_rows(rows: list[list[Any]], column_count: int) -> str:
    if not rows:
        return f'<tr><td class="center editable" colspan="{column_count}">本月暂无已录入记录</td></tr>'
    output = []
    for row in rows:
        if len(row) != column_count:
            raise MonthlyReportError(f"光大模板表格列数不匹配：期望 {column_count}，实际 {len(row)}")
        output.append("<tr>" + "".join(f'<td class="editable">{h(cell) or "—"}</td>' for cell in row) + "</tr>")
    return "\n      ".join(output)


def _everbright_sector_chart(counts: dict[str, int]) -> str:
    sectors = ["创新药", "医疗器械", "医疗服务", "消费医疗与医美", "其他/综合"]
    colors = ["#c83f20", "#ea5b20", "#f2a13a", "#d8755d", "#6b6b6b"]
    maximum = max((counts.get(sector, 0) for sector in sectors), default=1) or 1
    parts = ['<rect width="420" height="245" fill="#fff"/>']
    for index, (sector, color) in enumerate(zip(sectors, colors)):
        count = counts.get(sector, 0)
        y = 24 + index * 42
        width = 210 * count / maximum
        parts.extend(
            [
                f'<text x="18" y="{y + 14}" font-size="12" fill="#333">{h(sector)}</text>',
                f'<rect x="142" y="{y}" width="210" height="18" fill="#f3ece8"/>',
                f'<rect x="142" y="{y}" width="{width:.1f}" height="18" fill="{color}"/>',
                f'<text x="365" y="{y + 14}" font-size="12" fill="#333">{count}</text>',
            ]
        )
    return "".join(parts)


def _everbright_market_chart(records: list[dict[str, Any]]) -> str:
    values = [
        (clean_text(row.get("company") or row.get("ticker") or "公司"), safe_float(row.get("monthly_return_pct")))
        for row in records
    ]
    values = [(name, value) for name, value in values if value is not None][:5]
    if not values:
        return (
            '<rect width="780" height="280" fill="#fff"/>'
            '<text x="390" y="132" text-anchor="middle" font-size="18" fill="#6b6b6b">本期未接入经复核的月度行情序列</text>'
            '<text x="390" y="162" text-anchor="middle" font-size="12" fill="#888">不展示示意涨跌幅，避免形成错误判断</text>'
        )
    maximum = max(abs(value) for _, value in values) or 1
    parts = ['<rect width="780" height="280" fill="#fff"/><path d="M390 24V250" stroke="#999"/>']
    for index, (name, value) in enumerate(values):
        y = 35 + index * 44
        width = 260 * abs(value) / maximum
        x = 390 if value >= 0 else 390 - width
        color = "#c83f20" if value >= 0 else "#2f75b5"
        parts.extend(
            [
                f'<text x="15" y="{y + 15}" font-size="12" fill="#333">{h(_short_text(name, 18))}</text>',
                f'<rect x="{x:.1f}" y="{y}" width="{width:.1f}" height="20" fill="{color}"/>',
                f'<text x="675" y="{y + 15}" font-size="12" fill="#333">{value:g}%</text>',
            ]
        )
    return "".join(parts)


def _template_class_names(template: str) -> set[str]:
    class_attributes = re.findall(r"\bclass\s*=\s*([\"'])(.*?)\1", template, re.IGNORECASE | re.DOTALL)
    return {name for _, value in class_attributes for name in value.split()}


def _html_without_scripts(document: str) -> str:
    return re.sub(r"<script\b[^>]*>.*?</script>", "", document, flags=re.IGNORECASE | re.DOTALL)


def validate_html_template_contract(template: str) -> None:
    """Validate the exact, read-only Everbright source template."""
    template_hash = hashlib.sha256(template.encode("utf-8")).hexdigest()
    if template_hash != HTML_TEMPLATE_SHA256:
        raise MonthlyReportError("光大模板原件哈希不一致；不得修改原件，请恢复已批准版本")
    missing_markers = [marker for marker in HTML_TEMPLATE_STATIC_MARKERS if marker not in template]
    if missing_markers:
        raise MonthlyReportError("光大模板原件缺少版式标记：" + ", ".join(missing_markers))
    if len(HTML_PAGE_PATTERN.findall(template)) != HTML_TEMPLATE_PAGE_COUNT:
        raise MonthlyReportError("光大模板原件必须保持 10 页基础结构")
    if template.count('<table class="report-table">') != HTML_TEMPLATE_TABLE_COUNT:
        raise MonthlyReportError("光大模板原件基础表格数量不符合契约")
    tables = re.findall(r'<table class="report-table">(.*?)</table>', template, re.DOTALL)
    for index, table in enumerate(tables[:HTML_TEMPLATE_FACT_TABLE_COUNT], 1):
        headers = [h(html.unescape(value)) for value in re.findall(r"<th>(.*?)</th>", table, re.DOTALL)]
        if len(headers) < 2 or headers[0] != "序号" or headers[1] != "日期":
            raise MonthlyReportError(f"光大模板第 {index} 张事实表必须以序号、日期开头")
    observation_headers = [
        h(html.unescape(value)) for value in re.findall(r"<th>(.*?)</th>", tables[-1], re.DOTALL)
    ]
    if "日期" in observation_headers:
        raise MonthlyReportError("光大模板投资观察表不得增加日期列")
    toolbar = re.search(r'<div class="toolbar".*?</div>', template, re.DOTALL)
    toolbar_buttons = re.findall(
        r'<button\b[^>]*data-action="([^"]+)"[^>]*>(.*?)</button>',
        toolbar.group(0) if toolbar else "",
        re.DOTALL,
    )
    expected_buttons = [
        ("toggle-edit", "在线修改"),
        ("export-markdown", "导出 Markdown"),
        ("export-word", "导出 Word"),
        ("export-pdf", "导出 PDF"),
    ]
    normalized_buttons = [(action, clean_text(re.sub(r"<.*?>", "", label))) for action, label in toolbar_buttons]
    if normalized_buttons != expected_buttons:
        raise MonthlyReportError("光大模板工具栏必须依次为在线修改、导出 Markdown、导出 Word、导出 PDF")
    if template.count(REPORT_EXPORT_RUNTIME_ANCHOR) != 1:
        raise MonthlyReportError("光大模板必须包含唯一离线导出运行时锚点")
    if template.count(TEMPLATE_PREVIEW_RUNTIME_BLOCK) != 1:
        raise MonthlyReportError("光大模板必须包含唯一且有序的本地预览运行时块")
    if ".page-edit-controls" not in template or '[data-editor-ui] { display:none !important; }' not in template:
        raise MonthlyReportError("光大模板缺少编辑续页控件或打印隐藏契约")
    if "{{" in template or "}}" in template:
        raise MonthlyReportError("光大模板原件不得写入生成器占位符")
    if re.search(
        r"<(?:script|img)\b[^>]+\bsrc\s*=\s*[\"']https?://|<link\b[^>]+\bhref\s*=\s*[\"']https?://",
        template,
        re.IGNORECASE,
    ):
        raise MonthlyReportError("光大模板原件包含外部资源，不符合自包含契约")


def validate_rendered_html_contract(template: str, rendered_html: str) -> None:
    """Ensure the derivative report keeps the source template's visual system."""
    validate_html_template_contract(template)
    template_style = re.search(r"<style>.*?</style>", template, re.DOTALL)
    rendered_style = re.search(r"<style>.*?</style>", rendered_html, re.DOTALL)
    if not template_style or not rendered_style or template_style.group(0) != rendered_style.group(0):
        raise MonthlyReportError("HTML 渲染改变了光大模板原件的 CSS")
    page_count = len(re.findall(r'<section class="page">', rendered_html))
    if page_count < HTML_TEMPLATE_PAGE_COUNT:
        raise MonthlyReportError("HTML 渲染丢失光大模板基础页面")
    if rendered_html.count('<div class="page-header">') != page_count:
        raise MonthlyReportError("HTML 页面未完整复用光大页眉")
    if rendered_html.count('<div class="page-footer">') != page_count:
        raise MonthlyReportError("HTML 页面未完整复用光大页脚")
    if rendered_html.count("data:image/png;base64,") != page_count:
        raise MonthlyReportError("HTML 页面未完整复用光大内嵌标识")
    rendered_markup = _html_without_scripts(rendered_html)
    unexpected_classes = sorted(
        {
            name
            for _, value in re.findall(r"\bclass\s*=\s*([\"'])(.*?)\1", rendered_markup, re.IGNORECASE | re.DOTALL)
            for name in value.split()
        }
        - _template_class_names(template)
    )
    if unexpected_classes:
        raise MonthlyReportError("HTML 包含光大模板原件之外的 CSS 类：" + ", ".join(unexpected_classes))
    deprecated = [marker for marker in ("guangda-1", "--navy", "report-shell", "sector-chart") if marker in rendered_html]
    if deprecated:
        raise MonthlyReportError("HTML 仍包含已废弃错误版面：" + ", ".join(deprecated))
    demo = [marker for marker in HTML_TEMPLATE_DEMO_MARKERS if marker in rendered_markup]
    if demo:
        raise MonthlyReportError("HTML 仍包含模板演示数据：" + ", ".join(demo))
    if REPORT_EXPORT_RUNTIME_ANCHOR in rendered_html:
        raise MonthlyReportError("HTML 渲染后仍有未注入的离线导出运行时锚点")
    if "data-template-preview-runtime" in rendered_html:
        raise MonthlyReportError("HTML 渲染后仍有模板预览运行时引用")
    if '<script data-runtime="docx">' not in rendered_html or '<script data-runtime="report-export">' not in rendered_html:
        raise MonthlyReportError("HTML 渲染结果缺少内嵌 Markdown/Word/PDF 导出运行时")
    if "function addPageAfter(page)" not in rendered_html or "function deleteContinuationPage(page)" not in rendered_html:
        raise MonthlyReportError("HTML 渲染结果缺少手动续页和删除运行时")
    if re.search(r"\{\{[^{}]+\}\}", rendered_markup):
        raise MonthlyReportError("HTML 渲染后仍有未替换占位符")
    if re.search(
        r"<(?:script|img)\b[^>]+\bsrc\s*=\s*[\"']https?://|<link\b[^>]+\bhref\s*=\s*[\"']https?://",
        rendered_markup,
        re.IGNORECASE,
    ):
        raise MonthlyReportError("HTML 渲染结果包含外部资源，不符合自包含契约")
    rendered_tables = re.findall(r'<table class="report-table">(.*?)</table>', rendered_html, re.DOTALL)
    for index, table in enumerate(rendered_tables, 1):
        headers = [
            clean_text(html.unescape(re.sub(r"<.*?>", "", value)))
            for value in re.findall(r"<th>(.*?)</th>", table, re.DOTALL)
        ]
        if index == HTML_TEMPLATE_TABLE_COUNT:
            if "日期" in headers:
                raise MonthlyReportError("HTML 投资观察表不得增加日期列")
            continue
        if len(headers) < 2 or headers[:2] != ["序号", "日期"]:
            raise MonthlyReportError(f"HTML 第 {index} 张事实表必须以序号、日期开头")
        dates: list[str] = []
        for row in re.findall(r'<tr\b[^>]*data-record-id=.*?</tr>', table, re.DOTALL):
            cells = re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.DOTALL)
            dates.append(clean_text(html.unescape(re.sub(r"<.*?>", "", cells[1]))) if len(cells) > 1 else "")
        dated = [value for value in dates if value and value != "—"]
        if dated != sorted(dated) or any(value in {"", "—"} for value in dates[: len(dated)]):
            raise MonthlyReportError(f"HTML 第 {index} 张事实表未按日期升序排列或缺失日期未置后")


def _inject_export_runtimes(rendered_html: str) -> str:
    if rendered_html.count(REPORT_EXPORT_RUNTIME_ANCHOR) != 1:
        raise MonthlyReportError("HTML 缺少唯一离线导出运行时锚点")
    if rendered_html.count(TEMPLATE_PREVIEW_RUNTIME_BLOCK) != 1:
        raise MonthlyReportError("HTML 缺少唯一且有序的模板预览运行时块")
    runtime_specs = [
        ("docx", DOCX_RUNTIME_PATH, DOCX_RUNTIME_SHA256),
        ("report-export", REPORT_EXPORT_RUNTIME_PATH, REPORT_EXPORT_RUNTIME_SHA256),
    ]
    scripts: list[str] = []
    for runtime_name, runtime_path, expected_hash in runtime_specs:
        if not runtime_path.is_file():
            raise MonthlyReportError(f"离线导出运行时不存在：{runtime_path}")
        source_bytes = runtime_path.read_bytes()
        if hashlib.sha256(source_bytes).hexdigest() != expected_hash:
            raise MonthlyReportError(f"离线导出运行时哈希不一致：{runtime_path.name}")
        source = source_bytes.decode("utf-8").replace("</script", "<\\/script")
        scripts.append(f'<script data-runtime="{runtime_name}">\n{source}\n</script>')
    without_preview_runtime = rendered_html.replace(TEMPLATE_PREVIEW_RUNTIME_BLOCK, "", 1)
    return without_preview_runtime.replace(REPORT_EXPORT_RUNTIME_ANCHOR, "\n".join(scripts), 1)


def _is_industry_transaction(record: dict[str, Any]) -> bool:
    text = " ".join(
        clean_text(record.get(key)) for key in ("deal_type", "title", "asset")
    )
    return bool(re.search(r"并购|收购|合作|授权|license|\bBD\b|产业整合", text, re.IGNORECASE))


def _capital_market_bucket(record: dict[str, Any]) -> str:
    text = " ".join(clean_text(record.get(key)) for key in ("market", "ticker", "title", "event_type"))
    if re.search(r"港股|港交所|HKEX|18A|\bHK\b", text, re.IGNORECASE):
        return "hk"
    if re.search(r"A股|上交所|深交所|科创板|创业板|主板", text, re.IGNORECASE):
        return "a"
    return "us"


def render_html(model: dict[str, Any], template_path: Path = HTML_TEMPLATE_PATH) -> str:
    assert_model_publication_gate(model["records"])
    if not template_path.is_file():
        raise MonthlyReportError(f"光大模板原件不存在：{template_path}")
    template_before = template_path.read_bytes()
    template = template_before.decode("utf-8")
    validate_html_template_contract(template)

    records = model["records"]
    stats = model["stats"]
    analysis = model["analysis"]
    month_label = clean_text(model["month_label"])
    start, end = parse_month(model["report_month"])
    period = f"统计区间：{start.isoformat()} 至 {end.isoformat()}"
    disclosure = stats["deal_amount_disclosure_rate"] * 100

    body_records: dict[str, list[dict[str, Any]]] = {}
    overflow_records: dict[str, list[dict[str, Any]]] = {}
    for record_type in ("regulatory", "clinical", "policy", "industry_news"):
        body_records[record_type], overflow_records[record_type] = split_body_records(
            records.get(record_type, []), HTML_BODY_RECORD_LIMITS[record_type]
        )
    overflow_records["calendar"] = _sort_fact_records(records.get("calendar", []))

    page_matches = list(HTML_PAGE_PATTERN.finditer(template))
    pages = [match.group(0).replace("2026 年 7 月", month_label) for match in page_matches]

    # Page 1: summary and report metadata.
    page = pages[0]
    page = _replace_inner(page, r'(<h1 class="editable">)(.*?)(</h1>)', 0, h(model["title"]), "报告标题")
    subtitle = "——" + _short_text(analysis["executive_summary"], 34).lstrip("——")
    page = _replace_inner(page, r'(<div class="subtitle editable">)(.*?)(</div>)', 0, h(subtitle), "封面副标题")
    page = _replace_inner(page, r'(<div class="period editable">)(.*?)(</div>)', 0, h(period), "统计区间")
    summary_groups = [
        [
            f'<li class="editable"><strong>监管审批：</strong>本月收录 <span class="highlight">{stats["regulatory_count"]}</span> 起监管事件，具体状态以事实表和原文为准。</li>',
            f'<li class="editable"><strong>临床进展：</strong>本月收录 <span class="highlight">{stats["clinical_count"]}</span> 起关键临床事件。</li>',
            f'<li class="editable"><strong>观察：</strong>{h(_short_text(analysis["regulatory_clinical_observation"], 60))}</li>',
        ],
        [
            f'<li class="editable"><strong>投融资与产业交易：</strong>清洗后共 <span class="highlight">{stats["deal_count"]}</span> 起。</li>',
            f'<li class="editable"><strong>金额披露：</strong>{stats["deal_amount_disclosed_count"]} 起披露金额或区间，披露率 <span class="highlight">{disclosure:.0f}%</span>。</li>',
        ],
        [
            f'<li class="editable"><strong>资本市场：</strong>本月收录 <span class="highlight">{stats["capital_market_count"]}</span> 起事件。</li>',
            f'<li class="editable"><strong>政策与行业：</strong>{h(_short_text(analysis["policy_observation"], 60))}</li>',
        ],
    ]
    for index, items in enumerate(summary_groups):
        page = _replace_inner(page, r'(<ul class="bullet-list">)(.*?)(</ul>)', index, "\n          " + "\n          ".join(items) + "\n        ", "摘要")
    author = h(model["metadata"].get("author") or "医疗及相关业务基金部")
    author_html = f'<div class="author-row editable"><strong>{author}</strong>数据截止：{h(model["metadata"].get("data_as_of") or end.isoformat())}</div>'
    page = _replace_inner(
        page,
        r'(<div class="side-card">\s*<div class="card-title">本期作者</div>\s*<div class="card-body">)(.*?)(</div>\s*</div>)',
        0,
        "\n          " + author_html + "\n        ",
        "作者信息",
    )
    source_name_list = list(
        dict.fromkeys(clean_text(source.get("name")) for source in model["sources"] if clean_text(source.get("name")))
    )
    source_names = "、".join(source_name_list[:3])
    page = _replace_inner(
        page,
        r'(<div class="side-card">\s*<div class="card-title">资料来源</div>\s*<div class="card-body editable">)(.*?)(</div>)',
        0,
        h(source_names or "监管机构、交易所、公司公告及行业公开信息"),
        "资料来源",
    )
    page = _replace_inner(page, r'(<svg class="mini-chart"[^>]*>)(.*?)(</svg>)', 0, _everbright_market_chart(records.get("capital_market", [])), "封面行情图")
    pages[0] = page

    # Page 2: retain the original contents page and correct its live labels.
    page = pages[1].replace("4.1.1、示例：药品价格改革文件", "4.1.1、重点政策事件与影响")
    page = page.replace("4.1.2、示例：药品审评审批规则", "4.1.2、监管与支付趋势")
    page = page.replace("附录A：完整融资事件表", "附录A：正文外融资与产业交易")
    page = page.replace("附录B：完整获批列表", "附录B：正文外监管事件")
    page = page.replace("附录C：完整临床里程碑", "附录C：正文外临床事件")
    pages[1] = page

    regulatory_cells = lambda row: [
        _fact_date(row), row.get("company"), row.get("product_name"), row.get("indication"), row.get("regulator"),
        row.get("decision"), {"html": html_source(row)},
    ]
    clinical_cells = lambda row: [
        _fact_date(row), row.get("company") or row.get("sponsor"), row.get("product_name"), row.get("trial_id"),
        row.get("clinical_phase"), row.get("data_highlight") or row.get("recruitment_status"),
        {"html": html_source(row)},
    ]

    # Page 3: regulatory and clinical records.
    page = pages[2]
    trial_ids = sum(bool(clean_text(row.get("trial_id"))) for row in records.get("clinical", []))
    related_sources = {
        clean_text(source.get("url") or source.get("name"))
        for kind in ("regulatory", "clinical")
        for row in records.get(kind, [])
        for source in row.get("sources") or []
        if clean_text(source.get("url") or source.get("name"))
    }
    metric_html = "".join(
        f'<div class="metric"><div class="value editable">{h(value)}</div><div class="label">{h(label)}</div></div>'
        for value, label in [
            (stats["regulatory_count"], "重点监管事件"),
            (stats["clinical_count"], "关键临床节点"),
            (trial_ids, "含试验编号记录"),
            (len(related_sources), "相关唯一来源"),
        ]
    )
    page = _replace_inner(page, r'(<div class="metric-strip">)(.*?)(</div>\s*<h3 class="sub-title">)', 0, metric_html + "\n  ", "监管指标")
    page = _replace_inner(page, r'(<p class="editable">)(.*?)(</p>)', 0, h(_short_text(analysis["regulatory_clinical_observation"], 260)), "监管观察")
    page = _replace_table(page, 0, ["序号", "日期", "公司", "产品", "适应症", "监管机构", "决定", "来源"], _everbright_record_rows(body_records["regulatory"], regulatory_cells, 8))
    page = _replace_table(page, 1, ["序号", "日期", "公司/申办方", "资产", "试验编号", "阶段", "状态/数据", "来源"], _everbright_record_rows(body_records["clinical"], clinical_cells, 8))
    pages[2] = page

    # Page 4: private-market overview and a factual chart.
    page = pages[3]
    page = _replace_inner(page, r'(<p class="editable">)(.*?)(</p>)', 0, h(f"{month_label}，清洗后收录一级市场投融资、BD 与并购事件 {stats['deal_count']} 起；其中 {stats['deal_amount_disclosed_count']} 起披露金额或区间，披露率 {disclosure:.0f}%。"), "交易总览")
    page = _replace_inner(page, r'(<svg class="chart-svg"[^>]*>)(.*?)(</svg>)', 0, _everbright_sector_chart(stats["deals_by_sector"]), "交易赛道图")
    observations = [
        f'<span class="lead">赛道：</span>{h(_short_text(analysis["deal_observation"], 150))}',
        '<span class="lead">金额：</span>不同币种分别保留；潜在最高交易额、估值和已到账融资不作未经说明的合并。',
        '<span class="lead">证据：</span>正文按来源等级、证据状态、字段完整度和日期进行确定性精选。',
    ]
    for index, observation in enumerate(observations, 1):
        page = _replace_inner(page, r'(<p class="editable">)(.*?)(</p>)', index, observation, "交易结构观察")
    page = _replace_inner(page, r'(<span class="editable">)(.*?)(</span>)', 0, h(_short_text(analysis["deal_observation"], 120)), "交易提示")
    pages[3] = page

    deal_cells = lambda row: [
        _fact_date(row), row.get("company") or row.get("title"), row.get("asset") or row.get("title"),
        row.get("financing_round") or row.get("deal_type"), _amount_display(row),
        row.get("investors") or row.get("counterparties"), row.get("level_2_category") or normalize_sector(row.get("level_1_category")),
        {"html": html_source(row)},
    ]
    industry_deal_cells = lambda row: [
        _fact_date(row), row.get("deal_type"), row.get("asset") or row.get("title"),
        " / ".join(filter(None, [row.get("company"), row.get("counterparties") or row.get("investors")])),
        _amount_display(row), row.get("financing_round") or "—",
        row.get("level_2_category") or normalize_sector(row.get("level_1_category")), {"html": html_source(row)},
    ]
    sector_pages = {
        "创新药": (4, "创新药"),
        "医疗器械": (5, "医疗器械"),
        "医疗服务": (6, "医疗服务"),
        "消费医疗与医美": (7, "消费医疗与医美"),
    }
    used_deal_ids: set[str] = set()
    for sector, (page_index, sector_label) in sector_pages.items():
        sector_records = [row for row in records.get("deal", []) if normalize_sector(row.get("level_1_category")) == sector]
        financing = [row for row in sector_records if not _is_industry_transaction(row)]
        transactions = [row for row in sector_records if _is_industry_transaction(row)]
        financing_body, _ = split_body_records(financing, 4)
        transaction_body, _ = split_body_records(transactions, 3)
        used_deal_ids.update(clean_text(row.get("record_id")) for row in financing_body + transaction_body)
        page = pages[page_index]
        page = _replace_inner(page, r'(<p class="editable">)(.*?)(</p>)', 0, h(f"{sector_label}赛道本月共收录 {len(sector_records)} 起投融资、BD 或产业交易；正文精选 {len(financing_body) + len(transaction_body)} 起，其余进入附录。"), f"{sector_label}概览")
        page = _replace_table(page, 0, ["序号", "日期", "公司", "主营业务/资产", "轮次/类型", "金额", "投资机构/交易方", "细分赛道", "来源"], _everbright_record_rows(financing_body, deal_cells, 9))
        page = _replace_table(page, 1, ["序号", "日期", "交易类型", "标的/产品", "交易方", "交易金额", "阶段", "细分赛道", "来源"], _everbright_record_rows(transaction_body, industry_deal_cells, 9))
        pages[page_index] = page
    overflow_records["deal"] = _sort_fact_records(
        row for row in records.get("deal", []) if clean_text(row.get("record_id")) not in used_deal_ids
    )

    # Page 9: public-market events split by the template's three markets.
    capital_cells = lambda row: [
        _fact_date(row), row.get("company"), row.get("event_type") or row.get("title"),
        " / ".join(filter(None, [row.get("market"), row.get("ticker")])),
        row.get("progress") or row.get("title"), {"html": html_source(row)},
    ]
    capital_buckets = {key: [] for key in ("a", "hk", "us")}
    for row in records.get("capital_market", []):
        capital_buckets[_capital_market_bucket(row)].append(row)
    capital_body: dict[str, list[dict[str, Any]]] = {}
    used_capital_ids: set[str] = set()
    for key in capital_buckets:
        capital_body[key], _ = split_body_records(capital_buckets[key], 2)
        used_capital_ids.update(clean_text(row.get("record_id")) for row in capital_body[key])
    overflow_records["capital_market"] = _sort_fact_records(
        row for row in records.get("capital_market", []) if clean_text(row.get("record_id")) not in used_capital_ids
    )
    page = pages[8]
    capital_paragraphs = [
        f"{month_label}共收录 {len(records.get('capital_market', []))} 起 IPO、再融资、上市或其他资本市场事件；按 A 股、港股和美股中概分别展示。",
        f"本月收录 {len(capital_buckets['a'])} 起 A 股相关事件。",
        f"本月收录 {len(capital_buckets['hk'])} 起港股相关事件。",
        f"本月收录 {len(capital_buckets['us'])} 起美股或其他海外市场相关事件。",
        _short_text(analysis["capital_market_observation"], 42),
        "",
    ]
    for index, paragraph in enumerate(capital_paragraphs):
        page = _replace_inner(page, r'(<p class="editable">)(.*?)(</p>)', index, h(paragraph), "资本市场说明")
    page = _replace_table(page, 0, ["序号", "日期", "公司", "事件", "板块/代码", "本月进展", "来源"], _everbright_record_rows(capital_body["a"], capital_cells, 7) if capital_body["a"] else "")
    page = _replace_table(page, 1, ["序号", "日期", "公司", "事件", "通道/代码", "本月进展", "来源"], _everbright_record_rows(capital_body["hk"], capital_cells, 7) if capital_body["hk"] else "")
    page = _replace_table(page, 2, ["序号", "日期", "公司", "事件", "交易所/代码", "本月动态", "来源"], _everbright_record_rows(capital_body["us"], capital_cells, 7) if capital_body["us"] else "")
    page = _replace_inner(page, r'(<svg class="chart-svg"[^>]*>)(.*?)(</svg>)', 0, _everbright_market_chart(records.get("capital_market", [])), "资本市场图")
    page = _replace_inner(page, r'(<div class="chart-source editable">)(.*?)(</div>)', 0, "资料来源：标准化补充包、交易所及公司公告；行情缺失时不绘制示意走势", "行情来源")
    pages[8] = page

    # Page 10: policy, selected news, and investment observations.
    page = pages[9]
    policy_body = body_records["policy"]
    policy_pattern = r'(<h4 class="third-title editable">)(.*?)(</h4>)'
    paragraph_pattern = r'(<p class="editable">)(.*?)(</p>)'
    for index in range(2):
        row = policy_body[index] if index < len(policy_body) else None
        heading = f'<span data-record-id="{h(row.get("record_id"))}">{h(row.get("title"))}</span>' if row else "本月暂无新增重点政策"
        detail = (
            h(_short_text(row.get("impact_summary") or row.get("scope") or row.get("title"), 220))
            + "　来源：" + html_source(row)
            if row else "本月暂无已审阅政策记录。"
        )
        page = _replace_inner(page, policy_pattern, index, heading, "政策标题")
        page = _replace_inner(page, paragraph_pattern, index, detail, "政策说明")
    first_impact = policy_body[0].get("impact_summary") if policy_body else "本月暂无已审阅政策影响摘要。"
    page = _replace_inner(page, r'(<span class="editable">)(.*?)(</span>)', 0, h(_short_text(first_impact, 180)), "政策影响")
    trend_paragraphs = [
        f'<span class="lead">创新药与 BD：</span>{h(_short_text(analysis["deal_observation"], 55))}',
        f'<span class="lead">监管与临床：</span>{h(_short_text(analysis["regulatory_clinical_observation"], 55))}',
        f'<span class="lead">资本市场：</span>{h(_short_text(analysis["capital_market_observation"], 55))}',
    ]
    for index, value in enumerate(trend_paragraphs, 2):
        page = _replace_inner(page, paragraph_pattern, index, value, "行业趋势")
    news_items = "\n".join(
        f'<li data-record-id="{h(row.get("record_id"))}"><p class="editable"><strong>{h(_short_text(row.get("title"), 35))}：</strong>{h(_short_text(row.get("summary"), 55))}　来源：{html_source(row)}</p></li>'
        for row in body_records["industry_news"]
    ) or '<li><p class="editable">本月暂无已录入行业新闻。</p></li>'
    page = _replace_inner(page, r'(<ol style="padding-left:6mm; margin:2mm 0;">)(.*?)(</ol>)', 0, "\n" + news_items + "\n  ", "行业新闻")
    observations = analysis.get("investment_observations") or []
    page = _replace_table(
        page,
        0,
        ["观察方向", "本月结论", "下月跟踪重点"],
        _everbright_plain_rows(
            [[row.get("title"), row.get("conclusion"), row.get("next_month")] for row in observations[:3]],
            3,
        ),
    )
    page = _replace_inner(
        page,
        r'(<div class="note editable">)(.*?)(</div>)',
        0,
        "免责声明：本报告仅供信息研究，不构成投资建议；事实、数字与判断应在发布前完成人工审阅。",
        "免责声明",
    )
    pages[9] = page

    # Reassemble the ten immutable-template pages.
    output_parts: list[str] = []
    cursor = 0
    for match, page in zip(page_matches, pages):
        output_parts.append(template[cursor : match.start()])
        output_parts.append(page)
        cursor = match.end()
    output_parts.append(template[cursor:])
    rendered = "".join(output_parts)
    rendered = rendered.replace("<title>光大医疗健康行业月报模板</title>", f"<title>{h(model['title'])}</title>", 1)

    # Appendices clone the original header/footer/table visual system without changing the source template.
    header_source = pages[2]
    header_html = header_source[header_source.index('<div class="top-rule">') : header_source.index('<h2 class="section-title">')]
    generic_overflow = _sort_fact_records(
        overflow_records["capital_market"]
        + overflow_records["policy"]
        + overflow_records["industry_news"]
        + overflow_records["calendar"]
    )
    appendix_specs = [
        ("A", "正文外融资与产业交易", overflow_records["deal"], ["序号", "日期", "公司/事件", "类型", "资产/轮次", "金额", "交易方", "赛道", "来源"], deal_cells, 7),
        ("B", "正文外监管事件", overflow_records["regulatory"], ["序号", "日期", "公司", "产品", "适应症", "监管机构", "决定", "来源"], regulatory_cells, 7),
        ("C", "正文外临床事件", overflow_records["clinical"], ["序号", "日期", "公司/申办方", "资产", "试验编号", "阶段", "状态/数据", "来源"], clinical_cells, 7),
        (
            "D",
            "其他正文外记录",
            generic_overflow,
            ["序号", "日期", "类型", "主体", "事件", "状态/摘要", "来源"],
            lambda row: [
                _fact_date(row),
                _short_text(row.get("record_type") or row.get("event_type"), 18),
                _short_text(row.get("company") or row.get("issuer") or row.get("sponsor") or row.get("title"), 28),
                _short_text(row.get("product_name") or row.get("catalyst") or row.get("title"), 48),
                _short_text(row.get("decision") or row.get("data_highlight") or row.get("progress") or row.get("impact_summary") or row.get("summary"), 90),
                {"html": html_source(row)},
            ],
            3,
        ),
    ]
    appendix_pages: list[str] = []
    page_number = HTML_TEMPLATE_PAGE_COUNT + 1
    for letter, title, appendix_records, headers, builder, page_size in appendix_specs:
        for part_number, start_index in enumerate(range(0, len(appendix_records), page_size), 1):
            chunk = appendix_records[start_index : start_index + page_size]
            suffix = f"（{part_number}）" if len(appendix_records) > page_size else ""
            col_width = 100 / len(headers)
            colgroup = "".join(f'<col style="width:{col_width:.2f}%">' for _ in headers)
            appendix_pages.append(
                f'''\n<!-- 附录 {letter}{part_number}：{h(title)} -->
<section class="page">
  {header_html}
  <h2 class="section-title"><span class="num">附录{letter}、</span>{h(title)}{h(suffix)}</h2>
  <p class="editable">本页仅收录未进入固定正文容量的记录；全部事实保留原文链接。</p>
  <table class="report-table">
    <colgroup>{colgroup}</colgroup>
    <thead><tr>{''.join(f'<th>{h(header)}</th>' for header in headers)}</tr></thead>
    <tbody>{_everbright_record_rows(chunk, builder, len(headers))}</tbody>
  </table>
  <div class="page-footer">
    <div class="editable">医疗及相关业务基金部</div><div class="center">-{page_number}-</div><div class="right">行业研究定期报告</div>
  </div>
</section>'''
            )
            page_number += 1
    if appendix_pages:
        rendered = rendered.replace(
            REPORT_EXPORT_RUNTIME_ANCHOR,
            "".join(appendix_pages) + "\n\n" + REPORT_EXPORT_RUNTIME_ANCHOR,
            1,
        )

    rendered = _inject_export_runtimes(rendered)
    validate_rendered_html_contract(template, rendered)
    if template_path.read_bytes() != template_before:
        raise MonthlyReportError("生成过程修改了光大模板原件")
    return rendered


def register_monthly_report(
    runtime: Path,
    month: str,
    html_path: Path,
    stats: dict[str, Any],
    analysis: dict[str, Any],
    qa: dict[str, Any],
) -> str | None:
    db_path = runtime / "intelligence" / "healthcare_intelligence.sqlite3"
    if not db_path.is_file():
        return None
    report_id = stable_id("mr", month)
    try:
        with sqlite3.connect(db_path) as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS monthly_reports (
                    id TEXT PRIMARY KEY, report_month TEXT NOT NULL UNIQUE,
                    status TEXT NOT NULL DEFAULT 'draft', html_path TEXT NOT NULL,
                    stats_json TEXT NOT NULL, observations_text TEXT NOT NULL,
                    reviewed_by TEXT, reviewed_at TEXT, published_at TEXT,
                    created_at TEXT NOT NULL)"""
            )
            connection.execute(
                """INSERT INTO monthly_reports(id, report_month, status, html_path, stats_json,
                       observations_text, created_at)
                   VALUES(?,?,?,?,?,?,?)
                   ON CONFLICT(report_month) DO UPDATE SET
                       id=excluded.id, status='draft', html_path=excluded.html_path,
                       stats_json=excluded.stats_json, observations_text=excluded.observations_text,
                       reviewed_by=NULL, reviewed_at=NULL, published_at=NULL, created_at=excluded.created_at""",
                (
                    report_id,
                    month,
                    "draft",
                    str(html_path),
                    json.dumps(stats, ensure_ascii=False),
                    json.dumps(analysis, ensure_ascii=False),
                    dt.datetime.now().isoformat(timespec="seconds"),
                ),
            )
        return report_id
    except sqlite3.DatabaseError as exc:
        qa_warn(qa, "monthly_report_registration_failed", f"月报记录未写入 SQLite：{exc}")
        return None


def create_supplement_template(output: Path, month: str = "") -> Path:
    try:
        from openpyxl import Workbook
        from openpyxl.comments import Comment
        from openpyxl.formatting.rule import ColorScaleRule
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.worksheet.datavalidation import DataValidation
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise MonthlyReportError("生成 Excel 模板需要 openpyxl") from exc

    workbook = Workbook()
    workbook.remove(workbook.active)
    header_fill = PatternFill("solid", fgColor="173B57")
    header_font = Font(color="FFFFFF", bold=True)
    accent_fill = PatternFill("solid", fgColor="E7F0F5")
    for sheet_name, columns in SHEET_SCHEMAS.items():
        worksheet = workbook.create_sheet(sheet_name)
        worksheet.append(columns)
        worksheet.freeze_panes = "A2"
        worksheet.auto_filter.ref = f"A1:{worksheet.cell(1, len(columns)).coordinate}"
        worksheet.row_dimensions[1].height = 28
        for index, column in enumerate(columns, 1):
            cell = worksheet.cell(1, index)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.comment = Comment(f"字段：{column}。无法确认时留空，不要猜测。", "Codex")
            worksheet.column_dimensions[cell.column_letter].width = min(28, max(14, len(column) + 5))
        if sheet_name == "metadata":
            metadata_rows = [
                ["report_month", month, "报告月份，YYYY-MM"],
                ["data_as_of", "", "数据截止日期，YYYY-MM-DD"],
                ["author", "", "报告作者或团队"],
                ["scope_notes", "", "本月数据范围与口径说明"],
            ]
            for row in metadata_rows:
                worksheet.append(row)
            for row in worksheet.iter_rows(min_row=2, max_row=5, min_col=1, max_col=3):
                row[0].fill = accent_fill
                row[0].font = Font(bold=True, color="173B57")
        if "source_rating" in columns:
            validation = DataValidation(type="list", formula1='"A,B,C"', allow_blank=True)
            worksheet.add_data_validation(validation)
            col = columns.index("source_rating") + 1
            validation.add(f"{worksheet.cell(2, col).coordinate}:{worksheet.cell(500, col).coordinate}")
        if "evidence_status" in columns:
            validation = DataValidation(type="list", formula1='"primary,secondary,corroborated,unverified"', allow_blank=True)
            worksheet.add_data_validation(validation)
            col = columns.index("evidence_status") + 1
            validation.add(f"{worksheet.cell(2, col).coordinate}:{worksheet.cell(500, col).coordinate}")
        if "review_status" in columns:
            validation = DataValidation(type="list", formula1='"approved,pending_review,draft,rejected"', allow_blank=True)
            worksheet.add_data_validation(validation)
            col = columns.index("review_status") + 1
            validation.add(f"{worksheet.cell(2, col).coordinate}:{worksheet.cell(500, col).coordinate}")
        if "monthly_return_pct" in columns:
            col = columns.index("monthly_return_pct") + 1
            letter = worksheet.cell(1, col).column_letter
            worksheet.conditional_formatting.add(
                f"{letter}2:{letter}500",
                ColorScaleRule(start_type="min", start_color="2166AC", mid_type="num", mid_value=0, mid_color="F7F7F7", end_type="max", end_color="B2182B"),
            )
    workbook.properties.title = "医疗健康行业月报标准化补充数据包"
    workbook.properties.subject = "监管、临床、交易修正、资本市场、政策与日历"
    output.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output)
    return output


def validate_markdown_outputs(markdown: str, model: dict[str, Any], qa: dict[str, Any]) -> None:
    """Validate markdown output against the report model. Always runs."""
    markdown_headings = tuple(
        line.strip()
        for line in markdown.splitlines()
        if line.strip() in MARKDOWN_SECTION_HEADINGS
    )
    markdown_sections_passed = markdown_headings == MARKDOWN_SECTION_HEADINGS
    if not markdown_sections_passed:
        qa_error(
            qa,
            "markdown_sections_contract",
            "Markdown 章节缺失、重复或顺序不符合报告模型："
            f"期望 {' | '.join(MARKDOWN_SECTION_HEADINGS)}；实际 {' | '.join(markdown_headings) or '无'}",
        )

    markdown_title_passed = markdown.startswith(f"# {model['title']}\n")
    if not markdown_title_passed:
        qa_error(qa, "markdown_title_mismatch", "Markdown 标题与报告模型不一致")

    missing_fact_dates = [
        clean_text(record.get("record_id")) or f"{record_type}#unknown"
        for record_type, rows in model["records"].items()
        for record in rows
        if not _fact_date(record)
    ]
    fact_dates_passed = not missing_fact_dates
    if missing_fact_dates:
        preview = ", ".join(missing_fact_dates[:8])
        suffix = "…" if len(missing_fact_dates) > 8 else ""
        qa_warn(
            qa,
            "fact_date_missing",
            f"{len(missing_fact_dates)} 条事实缺少事件日期；显示为 — 并排在表格末尾：{preview}{suffix}",
        )

    record_count = sum(
        1 for rows in model["records"].values() for _ in rows
    )
    qa["metrics"]["report_record_count"] = record_count
    qa["checks"].append({"name": "markdown_section_contract", "passed": markdown_sections_passed})
    qa["checks"].append({"name": "markdown_title", "passed": markdown_title_passed})
    qa["checks"].append({"name": "fact_dates_complete", "passed": fact_dates_passed})


def validate_html_outputs(rendered_html: str, model: dict[str, Any], qa: dict[str, Any]) -> None:
    """Validate HTML output. Only runs when HTML is generated."""
    required_html_sections = (
        "1、</span>监管审批与临床进展",
        "2、</span>医疗及相关业务一级市场融资与产业交易",
        "3、</span>医疗及相关业务二级市场情况",
        "4、</span>政策与行业主要动态",
        "5、</span>投资观察与下月日历",
    )
    section_positions = [rendered_html.find(section) for section in required_html_sections]
    page_count = rendered_html.count('<section class="page">')
    html_sections_passed = (
        page_count >= HTML_TEMPLATE_PAGE_COUNT
        and all(position >= 0 for position in section_positions)
        and section_positions == sorted(section_positions)
    )
    if not html_sections_passed:
        qa_error(
            qa,
            "html_sections_contract",
            "HTML 未保持光大模板的 10 页基础结构或五个章节顺序",
        )

    rendered_markup = _html_without_scripts(rendered_html)
    if re.search(r"<(?:script|img)[^>]+src=[\"']https?://|<link[^>]+href=[\"']https?://", rendered_markup, re.IGNORECASE):
        qa_error(qa, "html_external_asset", "HTML 包含外部脚本、图片或样式资源")
    if re.search(r"\{\{[^{}]+\}\}", rendered_markup):
        qa_error(qa, "html_placeholder", "HTML 中存在未替换占位符")
    export_runtime_passed = (
        REPORT_EXPORT_RUNTIME_ANCHOR not in rendered_html
        and '<script data-runtime="docx">' in rendered_html
        and '<script data-runtime="report-export">' in rendered_html
    )
    if not export_runtime_passed:
        qa_error(qa, "html_export_runtime", "HTML 缺少内嵌离线 Markdown/Word/PDF 导出运行时")

    html_title_passed = f"<title>{h(model['title'])}</title>" in rendered_html
    if not html_title_passed:
        qa_error(qa, "html_title_mismatch", "HTML 标题与报告模型不一致")

    expected_record_ids = Counter(
        clean_text(record.get("record_id"))
        for rows in model["records"].values()
        for record in rows
        if clean_text(record.get("record_id"))
    )
    rendered_record_ids = Counter(
        html.unescape(value)
        for value in re.findall(r'\bdata-record-id\s*=\s*["\']([^"\']+)["\']', rendered_html, re.IGNORECASE)
    )
    record_count = sum(expected_record_ids.values())
    model_counts_passed = sum(rendered_record_ids.values()) == record_count
    if not model_counts_passed:
        qa_error(
            qa,
            "html_model_count_mismatch",
            f"HTML 承载 {sum(rendered_record_ids.values())} 条记录，报告模型期望 {record_count} 条",
        )
    record_coverage_passed = rendered_record_ids == expected_record_ids
    if not record_coverage_passed:
        missing = expected_record_ids - rendered_record_ids
        duplicated = rendered_record_ids - expected_record_ids
        details = []
        if missing:
            details.append("遗漏 " + ", ".join(sorted(missing)))
        if duplicated:
            details.append("重复或未知 " + ", ".join(sorted(duplicated)))
        qa_error(qa, "html_record_coverage", "HTML 正文与附录未完整覆盖报告记录：" + "；".join(details))

    qa["metrics"]["html_page_count"] = page_count
    qa["checks"].append({"name": "html_section_contract", "passed": html_sections_passed})
    qa["checks"].append({"name": "html_model_counts", "passed": model_counts_passed})
    qa["checks"].append({"name": "html_title", "passed": html_title_passed})
    qa["checks"].append({"name": "html_record_coverage", "passed": record_coverage_passed})
    qa["checks"].append({"name": "html_export_runtime", "passed": export_runtime_passed})
    qa["checks"].append({"name": "html_self_contained_assets", "passed": not any(item["code"] == "html_external_asset" for item in qa["errors"])})


def validate_rendered_outputs(markdown: str, rendered_html: str, model: dict[str, Any], qa: dict[str, Any]) -> None:
    """Backward-compatible wrapper: validates markdown always, HTML when provided."""
    validate_markdown_outputs(markdown, model, qa)
    if rendered_html:
        validate_html_outputs(rendered_html, model, qa)
