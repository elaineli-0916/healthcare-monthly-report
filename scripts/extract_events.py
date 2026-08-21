#!/usr/bin/env python3
"""LLM-based structured event extraction from unstructured text.

Used by the API endpoint POST /api/extract.
Returns a JSON preview that the user confirms before data enters
the events table.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))

from healthcare_assistant.backend.llm import LLMConfig, chat_complete

EXTRACTION_SYSTEM_PROMPT = """你是一个专业的医疗健康投研数据提取助手。
请从给定的非结构化文本中提取关键结构化字段，用于医疗行业月报。

规则：
1. 只提取文本中明确存在的信息，不得编造
2. 缺失字段返回 null，不要猜测填充
3. 金额统一提取为原始文本（含货币单位和数字）
4. 日期格式统一为 YYYY-MM-DD
5. 公司名称提取正式全称，不要用简称
6. 药品/器械名称提取通用名（如可能）或商品名
7. 临床阶段标准化为：临床前/I期/II期/III期/NDA/上市后
8. 审批类型标准化为：NDA/BLA/ANDA/器械注册/补充申请/CE认证

返回纯JSON，格式如下：
{
  "title": "事件标题（一句话概括）",
  "event_date": "YYYY-MM-DD",
  "event_family": "regulatory/clinical/financing/ipo",
  "event_type": "产品获批/注册申报/临床试验/投融资/并购/IPO/再融资/合作授权",
  "product_name": "药品或器械通用名",
  "indication": "获批/临床适应症",
  "approval_type": "NDA/BLA等",
  "regulator": "NMPA/FDA/EMA/CDE等",
  "decision": "获批/受理/拒绝等",
  "clinical_phase": "I期/II期/III期等",
  "trial_phase_detail": "如：III期关键注册试验",
  "trial_id": "NCT或CTR号",
  "clinical_outcome": "阳性/阴性/混合",
  "data_highlight": "关键疗效数据摘要，如 ORR 68%",
  "amount_text": "融资金额原文，如 约5亿元人民币",
  "financing_round": "天使轮/A轮/B轮/C轮/Pre-IPO/IPO/战略融资等",
  "company_name": "主要公司名称",
  "impact_direction": "正面/负面/中性",
  "impact_horizon": "短期/中期/长期",
  "confidence": 0.0-1.0
}"""


@dataclass
class ExtractionResult:
    extracted: dict[str, Any]
    confidence: float
    raw_text: str
    extraction_id: str = ""

    def __post_init__(self):
        if not self.extraction_id:
            self.extraction_id = _make_extraction_id(self.raw_text)


def _make_extraction_id(text: str) -> str:
    return "ext_" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


def _clean_json(raw: str) -> dict:
    """Extract JSON from possibly markdown-wrapped LLM response."""
    raw = raw.strip()
    m = re.search(r"\{[\s\S]*\}", raw)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            pass
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"error": "LLM返回的不是有效JSON", "raw": raw[:500]}


REQUIRED_FIELDS = ["title", "event_date", "event_family", "event_type"]

FAMILY_FIELD_MAP = {
    "regulatory": ["product_name", "indication", "approval_type", "regulator", "decision"],
    "clinical": ["product_name", "indication", "clinical_phase", "trial_phase_detail",
                 "trial_id", "clinical_outcome", "data_highlight"],
    "financing": ["amount_text", "financing_round", "company_name"],
    "ipo": ["amount_text", "company_name"],
}


def _normalize_extracted(raw: dict, event_family: str) -> dict:
    """Normalize and validate extracted fields."""
    out = {}
    for key in REQUIRED_FIELDS:
        out[key] = _clean_str(raw.get(key, ""))
    for key in FAMILY_FIELD_MAP.get(event_family, []):
        out[key] = _clean_str(raw.get(key, "")) or None
    # Additional common fields
    for key in ["impact_direction", "impact_horizon"]:
        out[key] = _clean_str(raw.get(key, "")) or "中性" if key == "impact_direction" else "短期"
    out["confidence"] = float(raw.get("confidence", 0.5))
    return out


def _clean_str(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def extract_events(
    text: str,
    event_family: str,
    llm: LLMConfig,
) -> ExtractionResult:
    """Extract structured event fields from unstructured text using LLM.

    Args:
        text: Raw unstructured text (CDE announcement, press release, etc.)
        event_family: 'regulatory', 'clinical', 'financing', or 'ipo'
        llm: LLM configuration

    Returns:
        ExtractionResult with extracted fields and confidence score
    """
    if not llm.configured:
        return ExtractionResult(
            extracted={"error": "LLM未配置"},
            confidence=0.0,
            raw_text=text,
        )

    user_prompt = f"事件类型：{event_family}\n\n文本内容：\n{text[:6000]}\n\n请提取结构化字段。"
    try:
        response = chat_complete(
            llm,
            [
                {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.1,
            timeout=120,
        )
        raw = _clean_json(response)
        normalized = _normalize_extracted(raw, event_family)
        confidence = float(normalized.get("confidence", 0.5))
        return ExtractionResult(
            extracted=normalized,
            confidence=confidence,
            raw_text=text,
        )
    except Exception as exc:
        return ExtractionResult(
            extracted={"error": f"提取失败: {exc}"},
            confidence=0.0,
            raw_text=text,
        )


def insert_confirmed_event(
    conn,
    extracted: dict,
    corrections: Optional[dict] = None,
) -> str:
    """Insert a confirmed (human-reviewed) event into the events table.

    Args:
        conn: sqlite3.Connection (read-write)
        extracted: The extracted fields (possibly modified by user)
        corrections: User corrections merged into extracted

    Returns:
        event_id of the inserted event
    """
    merged = dict(extracted)
    if corrections:
        merged.update(corrections)

    title = merged.get("title", "")
    event_date = merged.get("event_date", "")
    event_id = "evt_" + hashlib.sha256(
        f"{title}\x1f{event_date}".encode("utf-8")
    ).hexdigest()[:24]

    conn.execute(
        """INSERT OR REPLACE INTO events (
            id, event_family, event_type, title, event_date,
            amount_text, financing_round,
            regulator, decision,
            clinical_phase, clinical_outcome,
            source_type, product_name, indication, approval_type,
            trial_id, trial_phase_detail, data_highlight, review_status,
            impact_direction, impact_horizon, confidence,
            details_json, first_seen_at, last_seen_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            event_id,
            merged.get("event_family", ""),
            merged.get("event_type", ""),
            title,
            event_date,
            merged.get("amount_text"),
            merged.get("financing_round"),
            merged.get("regulator"),
            merged.get("decision"),
            merged.get("clinical_phase"),
            merged.get("clinical_outcome"),
            "manual",
            merged.get("product_name"),
            merged.get("indication"),
            merged.get("approval_type"),
            merged.get("trial_id"),
            merged.get("trial_phase_detail"),
            merged.get("data_highlight"),
            "approved",
            merged.get("impact_direction", "中性"),
            merged.get("impact_horizon", "短期"),
            float(merged.get("confidence", 0.8)),
            json.dumps(merged, ensure_ascii=False, default=str),
            event_date,
            event_date,
        ),
    )
    conn.commit()
    return event_id


# --- CLI entry point ---
if __name__ == "__main__":
    import os as _os

    if len(sys.argv) < 4 or sys.argv[1] != "extract":
        print("Usage: extract_events.py extract <text> <event_family>", file=sys.stderr)
        sys.exit(1)

    text = sys.argv[2]
    event_family = sys.argv[3]

    base_url = _os.environ.get("LLM_BASE_URL", "")
    api_key = _os.environ.get("LLM_API_KEY", "")
    model = _os.environ.get("LLM_MODEL", "")
    llm = LLMConfig(base_url=base_url, api_key=api_key, model=model)

    result = extract_events(text, event_family, llm)
    print(json.dumps({
        "extracted": result.extracted,
        "confidence": result.confidence,
        "raw_text": result.raw_text[:500],
        "extraction_id": result.extraction_id,
    }, ensure_ascii=False, default=str))
