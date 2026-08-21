#!/usr/bin/env python3
"""Healthcare Intelligence MCP server.

把 monitor-healthcare-intelligence 的 SQLite（healthcare_intelligence.sqlite3）
和每日看板（dashboard-data.json）暴露成 MCP 工具，让任何 Agent
（WorkBuddy / codex / claude）都能读到「已清洗、已去重、带原文链接」的医疗行业事实。

设计要点
--------
- 只读：以 mode=ro 连接，拒绝任何写操作。
- 路径固定：DB / 看板目录只来自环境变量（HCI_DB_PATH / HCI_DATA_DIR），
  不接收用户传入的任意路径，避免路径穿越。
- 强制原文链接：每条事实都带 sources（name + url + rating），并派生
  has_source_link 标记；无链接的事实可被 Agent 直接过滤掉，把
  「强制原文链接」规则固化在数据边界。
- 单代码库，两种 transport 一键切换：
    stdio（默认）  python server.py                 # 无常驻进程，按需拉起
    sse（网络）    python server.py --transport sse --port 8000

依赖：pip install fastmcp
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from fastmcp import FastMCP

# ---------------------------------------------------------------------------
# 配置（路径只来自环境变量，用户无法注入路径）
# ---------------------------------------------------------------------------
DB_PATH = Path(os.environ["HCI_DB_PATH"]).expanduser() if os.environ.get("HCI_DB_PATH") else None
DATA_DIR = Path(os.environ["HCI_DATA_DIR"]).expanduser() if os.environ.get("HCI_DATA_DIR") else None

mcp = FastMCP("healthcare-intelligence")


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------
def _clean(value) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split()).strip()


def _is_http(url: str) -> bool:
    url = _clean(url)
    if not url:
        return False
    scheme = urlsplit(url).scheme.lower()
    return scheme in ("http", "https") and bool(urlsplit(url).netloc)


def _extract_date(value) -> str:
    value = _clean(value)
    if not value:
        return ""
    match = re.search(r"(\d{4}-\d{2}-\d{2})", value)
    return match.group(1) if match else ""


# 简易金额提取（与 monthly_report.py 的 extract_amount 同思路，独立实现避免耦合）
_AMOUNT_RE = re.compile(
    r"([$€£¥]?\s*\d[\d,.]*\s*(?:亿|万|千|bn|m|k|million|billion|亿元|万美元|万人民币)?)",
    re.IGNORECASE,
)


def _extract_amount(text: str):
    text = _clean(text)
    if not text:
        return None, ""
    match = _AMOUNT_RE.search(text)
    if not match:
        return None, ""
    raw = match.group(1).replace(",", "").replace(" ", "")
    currency = ""
    if "亿" in raw or "bn" in raw.lower() or "billion" in raw.lower():
        currency = "CNY" if "亿" in raw else "USD"
        num = re.sub(r"[^\d.]", "", raw)
        try:
            value = float(num) * 100 if "亿" in raw else float(num) * 1000
        except ValueError:
            value = None
    elif "万" in raw or "m" in raw.lower() or "million" in raw.lower():
        currency = "CNY" if "万" in raw else "USD"
        num = re.sub(r"[^\d.]", "", raw)
        try:
            value = float(num) * 0.1 if "万" in raw else float(num)
        except ValueError:
            value = None
    else:
        currency = "USD" if "$" in raw else ("CNY" if "¥" in raw else "")
        num = re.sub(r"[^\d.]", "", raw)
        try:
            value = float(num)
        except ValueError:
            value = None
    return value, currency


def _connect() -> sqlite3.Connection:
    if DB_PATH is None:
        raise RuntimeError(
            "未配置 HCI_DB_PATH 环境变量，无法连接数据库。请在 mcp.json 的 env 中设置数据库绝对路径。"
        )
    if not DB_PATH.is_file():
        raise RuntimeError(f"数据库文件不存在：{DB_PATH}")
    connection = sqlite3.connect(f"{DB_PATH.resolve().as_uri()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def _tables(connection: sqlite3.Connection) -> set[str]:
    return {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _normalize_sources(connection: sqlite3.Connection, event_id: str) -> list[dict]:
    """从 event_sources 关联 articles 取来源，按 rating + 时间排序。"""
    sources: list[dict] = []
    tables = _tables(connection)
    if {"event_sources", "articles"}.issubset(tables):
        for item in connection.execute(
            """SELECT a.source_name, a.canonical_url, a.source_rating,
                      a.level_1_category, a.level_2_category, es.evidence_status
               FROM event_sources es JOIN articles a ON a.id = es.article_id
               WHERE es.event_id = ?
               ORDER BY a.source_rating, a.published_at""",
            (event_id,),
        ).fetchall():
            sources.append(
                {
                    "name": _clean(item["source_name"]),
                    "url": _clean(item["canonical_url"]),
                    "rating": _clean(item["source_rating"]),
                    "evidence_status": _clean(item["evidence_status"]),
                }
            )
    return sources


def _event_record(connection: sqlite3.Connection, row: sqlite3.Row) -> dict:
    details = {}
    if "details_json" in row.keys() and row["details_json"]:
        try:
            details = json.loads(row["details_json"]) or {}
        except (ValueError, TypeError):
            details = {}
    sources = _normalize_sources(connection, row["id"])
    amount_text = _clean(row["amount_text"] if "amount_text" in row.keys() else details.get("amount_text"))
    amount_value, currency = _extract_amount(amount_text)
    level_1 = _clean(details.get("level_1_category"))
    level_2 = _clean(details.get("level_2_category"))
    if sources:
        level_1 = level_1 or _clean(sources[0].get("level_1_category"))
        level_2 = level_2 or _clean(sources[0].get("level_2_category"))
    return {
        "record_id": f"events:{row['id']}",
        "record_type": "deal",
        "event_date": _extract_date(row["event_date"]),
        "title": _clean(row["title"]),
        "company": _clean(details.get("company_name") or details.get("company")),
        "deal_type": _clean(row["event_type"]),
        "financing_round": _clean(row["financing_round"] if "financing_round" in row.keys() else ""),
        "amount_text": amount_text,
        "amount_value": amount_value,
        "currency": currency or _clean(details.get("currency")),
        "investors": _clean(details.get("investors")),
        "counterparties": _clean(details.get("counterparties") or details.get("partner")),
        "asset": _clean(details.get("asset") or details.get("product_name")),
        "level_1_category": level_1,
        "level_2_category": level_2,
        "review_status": _clean(row["review_status"] if "review_status" in row.keys() else ""),
        "sources": sources,
        "has_source_link": any(_is_http(s["url"]) for s in sources),
        "origin_ref": f"{DB_PATH.name}#events:{row['id']}",
    }


def _article_record(row: sqlite3.Row, origin: str = "articles") -> dict:
    title = _clean(row["title"])
    url = _clean(row["canonical_url"] if "canonical_url" in row.keys() else (row["source_url"] if "source_url" in row.keys() else ""))
    rating = _clean(row["source_rating"] if "source_rating" in row.keys() else "B")
    event_type = _clean(row["event_type"] if "event_type" in row.keys() else "")
    amount_text = _clean(row["amount_text"] if "amount_text" in row.keys() else "")
    amount_value, currency = _extract_amount(amount_text)
    return {
        "record_id": f"{origin}:{row['id']}",
        "record_type": "industry_news",
        "event_date": _extract_date(row["published_at"] if "published_at" in row.keys() else ""),
        "published_at": _clean(row["published_at"] if "published_at" in row.keys() else ""),
        "title": title,
        "summary": _clean(row["summary"] if "summary" in row.keys() else (row["abstract"] if "abstract" in row.keys() else "")),
        "company": _clean(row["company"] if "company" in row.keys() else (row["company_name"] if "company_name" in row.keys() else "")),
        "deal_type": event_type,
        "amount_text": amount_text,
        "amount_value": amount_value,
        "currency": currency,
        "level_1_category": _clean(row["level_1_category"] if "level_1_category" in row.keys() else ""),
        "level_2_category": _clean(row["level_2_category"] if "level_2_category" in row.keys() else ""),
        "review_status": _clean(row["review_status"] if "review_status" in row.keys() else ""),
        "sources": [{"name": _clean(row["source_name"] if "source_name" in row.keys() else ""), "url": url, "rating": rating, "evidence_status": "secondary"}],
        "has_source_link": _is_http(url),
        "origin_ref": f"{DB_PATH.name}#{origin}:{row['id']}",
    }


# ---------------------------------------------------------------------------
# MCP 工具
# ---------------------------------------------------------------------------
@mcp.tool()
def search_medical_news(
    query: str = "",
    start_date: str = "",
    end_date: str = "",
    category: str = "",
    subcategory: str = "",
    only_linked: bool = False,
    limit: int = 50,
) -> dict:
    """检索医疗行业数据库（已清洗、已去重的事实）。

    Args:
        query: 关键词，匹配标题/公司/摘要（为空返回全部）。
        start_date / end_date: 闭区间日期 YYYY-MM-DD；留空不限。
        category: 按一级分类过滤（如 "1. 创新药" / "2. 医疗器械" / "3. 医疗服务" / "4. 消费医疗与医美" / "其他/综合"）。
        subcategory: 按二级分类过滤（如 "4.3 减重/代谢管理" / "1.5 AI制药" / "2.3 体外诊断（IVD）"）。
        only_linked: True 时只返回带原文链接的事实（强制来源可追溯）。
        limit: 返回条数上限（默认 50）。
    """
    connection = _connect()
    try:
        tables = _tables(connection)
        results: list[dict] = []
        seen: set[str] = set()
        q = _clean(query).lower()

        if "events" in tables:
            sql = "SELECT * FROM events WHERE 1=1"
            params: list[str] = []
            if start_date:
                sql += " AND event_date >= ?"
                params.append(start_date)
            if end_date:
                sql += " AND event_date <= ?"
                params.append(end_date)
            sql += " ORDER BY event_date DESC"
            for row in connection.execute(sql, params).fetchall():
                rec = _event_record(connection, row)
                if _match(rec, q, category, subcategory) and _dedupe(rec, seen):
                    results.append(rec)

        if "articles" in tables and len(results) < limit:
            sql = "SELECT * FROM articles WHERE 1=1"
            params = []
            if start_date:
                sql += " AND substr(replace(published_at, 'T', ' '), 1, 10) >= ?"
                params.append(start_date)
            if end_date:
                sql += " AND substr(replace(published_at, 'T', ' '), 1, 10) <= ?"
                params.append(end_date)
            sql += " ORDER BY published_at DESC"
            for row in connection.execute(sql, params).fetchall():
                rec = _article_record(row)
                if _match(rec, q, category, subcategory) and _dedupe(rec, seen):
                    results.append(rec)

        if only_linked:
            results = [r for r in results if r["has_source_link"]]
        return {
            "count": len(results[:limit]),
            "only_linked": only_linked,
            "records": results[:limit],
        }
    finally:
        connection.close()


@mcp.tool()
def get_record(record_id: str) -> dict:
    """按 record_id 取单条事实及其全部来源链接。

    record_id 形如 "events:42" 或 "articles:17"（来自 search 返回的 record_id）。
    若无任何 HTTP(S) 来源链接，has_source_link 为 False，调用方不应将其作为可追溯事实。
    """
    connection = _connect()
    try:
        if ":" not in record_id:
            raise ValueError("record_id 格式应为 <table>:<id>，如 events:42")
        table, rid = record_id.split(":", 1)
        if table not in ("events", "articles"):
            raise ValueError(f"不支持的表：{table}")
        row = connection.execute(f"SELECT * FROM {table} WHERE id = ?", (rid,)).fetchone()
        if row is None:
            raise ValueError(f"未找到记录：{record_id}")
        rec = _event_record(connection, row) if table == "events" else _article_record(row)
        return rec
    finally:
        connection.close()


@mcp.tool()
def get_daily_dashboard(report_date: str) -> dict:
    """读取某天的每日资讯看板（runtime/data/YYYY-MM-DD/dashboard-data.json）。

    需要配置 HCI_DATA_DIR 环境变量指向 runtime/data 目录。
    """
    if DATA_DIR is None:
        return {"error": "未配置 HCI_DATA_DIR，无法读取每日看板。"}
    target = DATA_DIR / report_date / "dashboard-data.json"
    if not target.is_file():
        return {"report_date": report_date, "found": False, "articles": []}
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        return {"report_date": report_date, "found": True, "error": str(exc), "articles": []}
    articles = []
    for index, art in enumerate(payload.get("articles") or []):
        if not isinstance(art, dict):
            continue
        url = _clean(art.get("canonical_url") or art.get("source_url") or art.get("url"))
        articles.append(
            {
                "index": index + 1,
                "title": _clean(art.get("title")),
                "summary": _clean(art.get("summary") or art.get("abstract")),
                "source_name": _clean(art.get("source_name") or art.get("source")),
                "source_url": url,
                "has_source_link": _is_http(url),
                "published_at": _clean(art.get("published_at") or art.get("publish_time")),
                "level_1_category": _clean(art.get("level_1_category")),
            }
        )
    return {"report_date": report_date, "found": True, "articles": articles}


@mcp.tool()
def list_sections() -> dict:
    """统计各 level_1_category（监管/临床/融资/资本市场/政策…）的事件数。"""
    connection = _connect()
    try:
        tables = _tables(connection)
        sections: dict[str, int] = {}
        if "events" in tables:
            for row in connection.execute("SELECT details_json FROM events").fetchall():
                if row["details_json"]:
                    try:
                        d = json.loads(row["details_json"]) or {}
                    except (ValueError, TypeError):
                        d = {}
                    key = _clean(d.get("level_1_category")) or "uncategorized"
                    sections[key] = sections.get(key, 0) + 1
        if "articles" in tables:
            for row in connection.execute("SELECT level_1_category FROM articles").fetchall():
                key = _clean(row["level_1_category"]) or "uncategorized"
                sections[key] = sections.get(key, 0) + 1
        return {"sections": dict(sorted(sections.items(), key=lambda x: -x[1]))}
    finally:
        connection.close()


@mcp.tool()
def get_stats(month: str) -> dict:
    """统计某月（YYYY-MM）的覆盖天数、事件数、金额披露率等概览指标。"""
    connection = _connect()
    try:
        tables = _tables(connection)
        start = f"{month}-01"
        end = f"{month}-31"
        coverage = set()
        deal_count = 0
        disclosed = 0
        total_amount = 0.0
        if "report_runs" in tables:
            for row in connection.execute(
                "SELECT report_date FROM report_runs WHERE report_date BETWEEN ? AND ?", (start, end)
            ).fetchall():
                d = _extract_date(row[0])
                if d:
                    coverage.add(d)
        if "events" in tables:
            for row in connection.execute(
                "SELECT * FROM events WHERE event_date BETWEEN ? AND ?", (start, end)
            ).fetchall():
                deal_count += 1
                amt, _ = _extract_amount(_clean(row["amount_text"] if "amount_text" in row.keys() else ""))
                if amt is not None:
                    disclosed += 1
                    total_amount += amt
        return {
            "month": month,
            "coverage_days": len(coverage),
            "deal_count": deal_count,
            "amount_disclosed_count": disclosed,
            "disclosure_rate": round(disclosed / deal_count, 2) if deal_count else 0.0,
            "total_disclosed_amount_mn": round(total_amount, 1),
        }
    finally:
        connection.close()


# ---------------------------------------------------------------------------
# 内部匹配 / 去重辅助
# ---------------------------------------------------------------------------
def _match(rec: dict, q: str, category: str, subcategory: str) -> bool:
    if category and _clean(rec.get("level_1_category")) != _clean(category):
        return False
    if subcategory and _clean(rec.get("level_2_category")) != _clean(subcategory):
        return False
    if not q:
        return True
    haystack = " ".join(
        str(rec.get(k, "")) for k in ("title", "company", "summary", "deal_type", "asset")
    ).lower()
    return q in haystack


def _dedupe(rec: dict, seen: set[str]) -> bool:
    key = _clean(rec.get("title")) + "|" + _clean(rec.get("company")) + "|" + rec.get("event_date", "")
    if key in seen:
        return False
    seen.add(key)
    return True


# ---------------------------------------------------------------------------
# 入口：默认 stdio；--transport sse 切网络模式
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import sys

    transport = "stdio"
    port = 8000
    for i, arg in enumerate(sys.argv[1:]):
        if arg == "--transport" and i + 1 < len(sys.argv[1:]):
            transport = sys.argv[i + 2]
        elif arg == "--port" and i + 1 < len(sys.argv[1:]):
            port = int(sys.argv[i + 2])
    if transport == "sse":
        mcp.run(transport="sse", host="0.0.0.0", port=port)
    else:
        mcp.run(transport="stdio")
