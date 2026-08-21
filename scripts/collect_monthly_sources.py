#!/usr/bin/env python3
"""Collect a small set of traceable monthly candidates into the supplement workbook.

The command is deliberately separate from report generation. It currently supports:
- newly posted industry-sponsored interventional studies with China locations from
  ClinicalTrials.gov API v2;
- one RSS/Atom feed, defaulting to EMA's new human medicines feed.

Every collected row is pending_review. Existing rows are never edited or deleted.
"""

from __future__ import annotations

import argparse
import calendar
import datetime as dt
import hashlib
import html
import json
import os
import re
import tempfile
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

from monthly_report import SHEET_SCHEMAS, create_supplement_template


CLINICALTRIALS_ENDPOINT = "https://clinicaltrials.gov/api/v2/studies"
DEFAULT_RSS_URL = "https://www.ema.europa.eu/en/new-human-medicine-new.xml"
USER_AGENT = "healthcare-monthly-report/0.1 (local research workflow)"
MONTH_PATTERN = re.compile(r"^\d{4}-\d{2}$")

PHASE_LABELS = {
    "EARLY_PHASE1": "早期 I 期",
    "PHASE1": "I 期",
    "PHASE2": "II 期",
    "PHASE3": "III 期",
    "PHASE4": "IV 期",
    "NA": "不适用",
}

STATUS_LABELS = {
    "NOT_YET_RECRUITING": "尚未招募",
    "RECRUITING": "招募中",
    "ENROLLING_BY_INVITATION": "邀请招募",
    "ACTIVE_NOT_RECRUITING": "进行中，停止招募",
    "COMPLETED": "已完成",
    "SUSPENDED": "已暂停",
    "TERMINATED": "已终止",
    "WITHDRAWN": "已撤回",
    "UNKNOWN": "未知",
}


class CollectionError(RuntimeError):
    """Raised when an input, source, or workbook cannot be handled safely."""


def month_bounds(month: str) -> tuple[dt.date, dt.date]:
    if not MONTH_PATTERN.fullmatch(month):
        raise CollectionError("月份格式应为 YYYY-MM")
    year, number = (int(part) for part in month.split("-"))
    if not 1 <= number <= 12:
        raise CollectionError("月份格式应为 YYYY-MM")
    return dt.date(year, number, 1), dt.date(year, number, calendar.monthrange(year, number)[1])


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = html.unescape(str(value))
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def stable_id(prefix: str, *parts: Any) -> str:
    payload = "\x1f".join(clean_text(part).casefold() for part in parts)
    return f"{prefix}_{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:24]}"


def http_get(url: str, *, timeout: int = 30) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json, application/xml, text/xml, */*"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def save_raw(raw_dir: Path, month: str, source_slug: str, suffix: str, raw: bytes) -> tuple[Path, str]:
    digest = hashlib.sha256(raw).hexdigest()
    path = raw_dir / f"{month}-{source_slug}-{digest[:12]}.{suffix}"
    if not path.exists():
        path.write_bytes(raw)
    return path, digest


def _clinical_api_url(start: dt.date, end: dt.date, page_size: int, page_token: str = "", query: str = "") -> str:
    advanced = (
        f"AREA[StudyFirstPostDate]RANGE[{start.isoformat()}, {end.isoformat()}] "
        "AND AREA[LocationCountry]China "
        "AND AREA[LeadSponsorClass]INDUSTRY "
        "AND AREA[StudyType]INTERVENTIONAL"
    )
    params = {
        "filter.advanced": advanced,
        "pageSize": str(page_size),
        "format": "json",
    }
    if query:
        params["query.term"] = query
    if page_token:
        params["pageToken"] = page_token
    return f"{CLINICALTRIALS_ENDPOINT}?{urllib.parse.urlencode(params)}"


def fetch_clinical_trials(month: str, *, max_records: int = 200, query: str = "") -> tuple[list[dict[str, Any]], bytes, bool]:
    start, end = month_bounds(month)
    studies: list[dict[str, Any]] = []
    pages: list[dict[str, Any]] = []
    token = ""
    truncated = False
    while len(studies) < max_records:
        page_size = min(1000, max_records - len(studies))
        url = _clinical_api_url(start, end, page_size, token, query)
        payload = json.loads(http_get(url).decode("utf-8"))
        if not isinstance(payload, dict) or not isinstance(payload.get("studies", []), list):
            raise CollectionError("ClinicalTrials.gov 返回结构异常")
        pages.append(payload)
        studies.extend(payload.get("studies", []))
        token = clean_text(payload.get("nextPageToken"))
        if not token:
            break
    if token:
        truncated = True
    raw = json.dumps({"pages": pages}, ensure_ascii=False, indent=2).encode("utf-8")
    return studies[:max_records], raw, truncated


def _first(values: Any) -> Any:
    return values[0] if isinstance(values, list) and values else ""


def clinical_candidate(study: dict[str, Any]) -> dict[str, Any] | None:
    protocol = study.get("protocolSection") or {}
    identification = protocol.get("identificationModule") or {}
    status = protocol.get("statusModule") or {}
    sponsor_module = protocol.get("sponsorCollaboratorsModule") or {}
    design = protocol.get("designModule") or {}
    conditions = protocol.get("conditionsModule") or {}
    interventions_module = protocol.get("armsInterventionsModule") or {}
    outcomes = protocol.get("outcomesModule") or {}

    nct_id = clean_text(identification.get("nctId"))
    posted_date = clean_text((status.get("studyFirstPostDateStruct") or {}).get("date"))
    if not nct_id or not posted_date:
        return None

    sponsor = clean_text((sponsor_module.get("leadSponsor") or {}).get("name"))
    phases = [PHASE_LABELS.get(clean_text(value), clean_text(value)) for value in design.get("phases", [])]
    interventions = interventions_module.get("interventions") or []
    product = clean_text((_first(interventions) or {}).get("name")) if interventions else ""
    primary_outcomes = outcomes.get("primaryOutcomes") or []
    primary_endpoint = clean_text((_first(primary_outcomes) or {}).get("measure")) if primary_outcomes else ""
    enrollment = (design.get("enrollmentInfo") or {}).get("count", "")
    title = clean_text(identification.get("briefTitle") or identification.get("officialTitle"))
    status_code = clean_text(status.get("overallStatus"))

    return {
        "sheet": "clinical",
        "record_id": stable_id("ctg", nct_id, "first-posted"),
        "event_date": posted_date,
        "company": sponsor,
        "sponsor": sponsor,
        "product_name": product,
        "indication": "；".join(clean_text(value) for value in conditions.get("conditions", []) if clean_text(value)),
        "trial_id": nct_id,
        "clinical_phase": " / ".join(value for value in phases if value),
        "recruitment_status": STATUS_LABELS.get(status_code, status_code),
        "enrollment": enrollment,
        "primary_endpoint": primary_endpoint,
        "data_highlight": "",
        "title": title or f"{nct_id} 临床试验新登记",
        "source_name": "ClinicalTrials.gov",
        "source_url": f"https://clinicaltrials.gov/study/{nct_id}",
        "source_rating": "A",
        "evidence_status": "primary",
        "review_status": "pending_review",
        "notes": "自动采集候选；日期为 ClinicalTrials.gov 首次发布日期，仅代表注册记录发布，不代表临床结果。",
    }


def parse_clinical_trials(raw: bytes) -> list[dict[str, Any]]:
    payload = json.loads(raw.decode("utf-8"))
    if isinstance(payload.get("pages"), list):
        studies = [study for page in payload["pages"] for study in (page.get("studies") or [])]
    else:
        studies = payload.get("studies") or []
    if not isinstance(studies, list):
        raise CollectionError("ClinicalTrials.gov fixture 结构异常")
    return [candidate for study in studies if (candidate := clinical_candidate(study))]


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child_text(element: ET.Element, names: set[str]) -> str:
    for child in element:
        if _local_name(child.tag) in names:
            return clean_text("".join(child.itertext()))
    return ""


def _entry_link(element: ET.Element, base_url: str) -> str:
    for child in element:
        if _local_name(child.tag) != "link":
            continue
        href = clean_text(child.attrib.get("href"))
        if href:
            return urllib.parse.urljoin(base_url, href)
        text = clean_text("".join(child.itertext()))
        if text:
            return urllib.parse.urljoin(base_url, text)
    return ""


def parse_feed_date(value: str) -> dt.date | None:
    text = clean_text(value)
    if not text:
        return None
    try:
        return parsedate_to_datetime(text).date()
    except (TypeError, ValueError, OverflowError):
        pass
    try:
        return dt.datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        match = re.search(r"\d{4}-\d{2}-\d{2}", text)
        return dt.date.fromisoformat(match.group(0)) if match else None


def parse_rss(raw: bytes, *, month: str, source_name: str, source_url: str, sheet: str, source_rating: str) -> list[dict[str, Any]]:
    if sheet not in {"regulatory", "clinical", "policy"}:
        raise CollectionError("RSS 目前只支持写入 regulatory、clinical 或 policy")
    start, end = month_bounds(month)
    root = ET.fromstring(raw)
    entries = [node for node in root.iter() if _local_name(node.tag) in {"item", "entry"}]
    candidates: list[dict[str, Any]] = []
    for entry in entries:
        title = _child_text(entry, {"title"})
        link = _entry_link(entry, source_url)
        published = _child_text(entry, {"pubdate", "published", "updated", "date"})
        published_date = parse_feed_date(published)
        if not title or not link or not published_date or not (start <= published_date <= end):
            continue
        summary = _child_text(entry, {"description", "summary", "content"})
        common = {
            "sheet": sheet,
            "record_id": stable_id("rss", source_name, link, published_date.isoformat()),
            "event_date": published_date.isoformat(),
            "title": title,
            "source_name": source_name,
            "source_url": link,
            "source_rating": source_rating,
            "evidence_status": "unverified",
            "review_status": "pending_review",
            "notes": f"RSS 候选；日期为 feed 发布日期，人工打开原文核验事件性质后再批准。摘要：{summary[:300]}",
        }
        if sheet == "regulatory":
            common["regulator"] = source_name
        elif sheet == "policy":
            common["issuer"] = source_name
        candidates.append(common)
    return candidates


def _workbook_headers(worksheet: Any) -> list[str]:
    return [clean_text(cell.value) for cell in worksheet[1] if clean_text(cell.value)]


def append_candidates(output: Path, month: str, candidates: list[dict[str, Any]]) -> dict[str, int]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise CollectionError("写入 Excel 需要 openpyxl") from exc

    output.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temporary_name = tempfile.mkstemp(suffix=".xlsx", dir=output.parent)
    os.close(file_descriptor)
    temporary = Path(temporary_name)
    workbook = None
    try:
        if output.exists():
            workbook = load_workbook(output)
        else:
            create_supplement_template(temporary, month)
            workbook = load_workbook(temporary)

        if "metadata" not in workbook.sheetnames:
            raise CollectionError("Excel 缺少 metadata Sheet")
        metadata = {clean_text(row[0].value): clean_text(row[1].value) for row in workbook["metadata"].iter_rows(min_row=2) if row}
        existing_month = metadata.get("report_month")
        if existing_month and existing_month != month:
            raise CollectionError(f"Excel 月份为 {existing_month}，与命令月份 {month} 不一致")

        stats = {"added": 0, "duplicate": 0}
        by_sheet: dict[str, list[dict[str, Any]]] = {}
        for candidate in candidates:
            by_sheet.setdefault(clean_text(candidate.get("sheet")), []).append(candidate)

        for sheet, rows in by_sheet.items():
            if sheet not in workbook.sheetnames or sheet not in SHEET_SCHEMAS:
                raise CollectionError(f"Excel 缺少受支持的 Sheet：{sheet}")
            worksheet = workbook[sheet]
            headers = _workbook_headers(worksheet)
            missing = [column for column in SHEET_SCHEMAS[sheet] if column not in headers]
            if missing:
                raise CollectionError(f"Sheet {sheet} 缺少字段：{', '.join(missing)}")
            index = {header: position for position, header in enumerate(headers)}
            existing_ids: set[str] = set()
            existing_keys: set[tuple[str, str, str]] = set()
            for values in worksheet.iter_rows(min_row=2, values_only=True):
                record = {header: values[position] if position < len(values) else "" for header, position in index.items()}
                if clean_text(record.get("record_id")):
                    existing_ids.add(clean_text(record.get("record_id")))
                existing_keys.add((clean_text(record.get("event_date") or record.get("expected_date")), clean_text(record.get("title")), clean_text(record.get("source_url"))))
            rows.sort(key=lambda row: (clean_text(row.get("event_date") or row.get("expected_date")), clean_text(row.get("title")), clean_text(row.get("record_id"))))
            for candidate in rows:
                candidate_id = clean_text(candidate.get("record_id"))
                candidate_key = (clean_text(candidate.get("event_date") or candidate.get("expected_date")), clean_text(candidate.get("title")), clean_text(candidate.get("source_url")))
                if candidate_id in existing_ids or candidate_key in existing_keys:
                    stats["duplicate"] += 1
                    continue
                candidate["review_status"] = "pending_review"
                worksheet.append([candidate.get(header, "") for header in headers])
                existing_ids.add(candidate_id)
                existing_keys.add(candidate_key)
                stats["added"] += 1

        workbook.save(temporary)
        workbook.close()
        workbook = None
        os.replace(temporary, output)
        return stats
    finally:
        if workbook is not None:
            workbook.close()
        temporary.unlink(missing_ok=True)


def collect_sources(
    *,
    month: str,
    output: Path,
    raw_dir: Path,
    fixture_dir: Path | None = None,
    include_clinicaltrials: bool = True,
    include_rss: bool = True,
    rss_url: str = DEFAULT_RSS_URL,
    rss_name: str = "EMA",
    rss_sheet: str = "regulatory",
    rss_rating: str = "A",
    clinical_query: str = "",
    max_records: int = 200,
) -> dict[str, Any]:
    month_bounds(month)
    raw_dir.mkdir(parents=True, exist_ok=True)
    fetched_at = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    candidates: list[dict[str, Any]] = []
    sources: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []

    if include_clinicaltrials:
        try:
            if fixture_dir:
                raw = (fixture_dir / "clinicaltrials.json").read_bytes()
                clinical_candidates = parse_clinical_trials(raw)
                truncated = False
            else:
                studies, raw, truncated = fetch_clinical_trials(month, max_records=max_records, query=clinical_query)
                clinical_candidates = [candidate for study in studies if (candidate := clinical_candidate(study))]
            raw_path, raw_hash = save_raw(raw_dir, month, "clinicaltrials-gov", "json", raw)
            candidates.extend(clinical_candidates)
            source_status = "WARN" if truncated or not clinical_candidates else "PASS"
            sources.append({"source": "ClinicalTrials.gov", "status": source_status, "candidate_count": len(clinical_candidates), "raw_path": str(raw_path), "raw_sha256": raw_hash, "truncated": truncated})
        except Exception as exc:
            failures.append({"source": "ClinicalTrials.gov", "error": str(exc)})

    if include_rss:
        try:
            raw = (fixture_dir / "rss.xml").read_bytes() if fixture_dir else http_get(rss_url)
            rss_candidates = parse_rss(raw, month=month, source_name=rss_name, source_url=rss_url, sheet=rss_sheet, source_rating=rss_rating)
            slug = re.sub(r"[^a-z0-9]+", "-", rss_name.casefold()).strip("-") or "rss"
            raw_path, raw_hash = save_raw(raw_dir, month, f"{slug}-rss", "xml", raw)
            candidates.extend(rss_candidates)
            sources.append({"source": rss_name, "status": "PASS" if rss_candidates else "WARN", "candidate_count": len(rss_candidates), "raw_path": str(raw_path), "raw_sha256": raw_hash})
        except Exception as exc:
            failures.append({"source": rss_name, "error": str(exc)})

    if not sources:
        return {"status": "BLOCK", "month": month, "fetched_at": fetched_at, "sources": [], "failures": failures, "added": 0, "duplicate": 0, "output": str(output)}

    merge_stats = append_candidates(output, month, candidates)
    status = "WARN" if failures or any(source.get("status") == "WARN" for source in sources) else "PASS"
    return {
        "status": status,
        "month": month,
        "fetched_at": fetched_at,
        "sources": sources,
        "failures": failures,
        **merge_stats,
        "output": str(output),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="采集 ClinicalTrials.gov 与 RSS 月度候选并追加到待审核 Excel")
    parser.add_argument("--month", required=True, help="报告月份，YYYY-MM")
    parser.add_argument("--output", required=True, help="YYYY-MM-monthly-supplement.xlsx 路径；不存在时自动创建")
    parser.add_argument("--raw-dir", help="原始响应目录；默认在 Excel 同目录创建 YYYY-MM-source-raw")
    parser.add_argument("--fixture-dir", help="离线测试目录，包含 clinicaltrials.json 和 rss.xml")
    parser.add_argument("--skip-clinicaltrials", action="store_true", help="不采集 ClinicalTrials.gov")
    parser.add_argument("--skip-rss", action="store_true", help="不采集 RSS")
    parser.add_argument("--clinical-query", default="", help="可选的 ClinicalTrials.gov query.term，用于限制公司、资产或适应症")
    parser.add_argument("--max-records", type=int, default=200, help="ClinicalTrials.gov 最多候选数，默认 200；超过时摘要标记 WARN")
    parser.add_argument("--rss-url", default=DEFAULT_RSS_URL, help="RSS/Atom URL，默认 EMA 新人用药品")
    parser.add_argument("--rss-name", default="EMA", help="RSS 来源名称")
    parser.add_argument("--rss-sheet", choices=("regulatory", "clinical", "policy"), default="regulatory", help="RSS 候选写入的 Sheet")
    parser.add_argument("--rss-rating", choices=("A", "B", "C"), default="A", help="RSS 来源证据等级")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if args.skip_clinicaltrials and args.skip_rss:
        parser.error("至少保留一个来源")
    if args.max_records < 1:
        parser.error("--max-records 必须大于 0")

    output = Path(args.output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    raw_dir = Path(args.raw_dir).expanduser().resolve() if args.raw_dir else output.parent / f"{args.month}-source-raw"
    fixture_dir = Path(args.fixture_dir).expanduser().resolve() if args.fixture_dir else None
    print(f"月份：{args.month}")
    print(f"候选 Excel：{output}")
    print(f"原始响应：{raw_dir}")
    print("不会生成月报、发送邮件或自动批准候选。")
    result = collect_sources(
        month=args.month,
        output=output,
        raw_dir=raw_dir,
        fixture_dir=fixture_dir,
        include_clinicaltrials=not args.skip_clinicaltrials,
        include_rss=not args.skip_rss,
        rss_url=args.rss_url,
        rss_name=args.rss_name,
        rss_sheet=args.rss_sheet,
        rss_rating=args.rss_rating,
        clinical_query=args.clinical_query,
        max_records=args.max_records,
    )
    summary_path = output.parent / f"{args.month}-collection-summary.json"
    summary_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(f"采集摘要：{summary_path}")
    return 1 if result["status"] == "BLOCK" else 0


if __name__ == "__main__":
    raise SystemExit(main())
