# -*- coding: utf-8 -*-
"""Shared CSV, price-normalization, and source-tracking helpers."""

from __future__ import annotations

import os
import re
import statistics
import tempfile
import unicodedata
from pathlib import Path
from typing import Iterable

import pandas as pd


PRICE_COLUMNS = [
    "chemical_name",
    "median_price_per_kg",
    "avg_price_per_kg",
    "min_price_per_kg",
    "max_price_per_kg",
    "valid_count",
    "total_count",
    "unit",
    "scraped_at",
]

AUDIT_COLUMNS = [
    "价格来源",
    "价格来源URL",
    "价格统计口径",
    "价格获取结果",
    "未获取原因",
    "价格匹配状态",
    "价格匹配说明",
]

QUOTE_COLUMNS = [
    "chemical_name",
    "source",
    "title",
    "supplier",
    "price_raw",
    "price",
    "unit",
    "price_low",
    "price_high",
    "price_per_kg",
    "match_method",
    "source_url",
    "search_url",
    "region",
    "scraped_at",
]

SUMMARY_COLUMNS = PRICE_COLUMNS + [
    "source",
    "source_urls",
    "match_status",
    "match_reason",
    "match_method",
]

_MASS_FACTORS = {
    "吨": 1000.0,
    "公吨": 1000.0,
    "t": 1000.0,
    "千克": 1.0,
    "公斤": 1.0,
    "kg": 1.0,
    "斤": 0.5,
    "磅": 0.45359237,
    "lb": 0.45359237,
    "克": 0.001,
    "g": 0.001,
    "毫克": 0.000001,
    "mg": 0.000001,
}

_UNIT_ALIASES = {
    "kgs": "kg",
    "公斤": "公斤",
    "千克": "千克",
    "kg": "kg",
    "吨": "吨",
    "公吨": "公吨",
    "t": "t",
    "克": "克",
    "g": "g",
    "毫克": "毫克",
    "mg": "mg",
    "斤": "斤",
    "磅": "磅",
    "lb": "lb",
    "升": "升",
    "l": "L",
    "毫升": "毫升",
    "ml": "mL",
    "桶": "桶",
    "瓶": "瓶",
    "袋": "袋",
    "箱": "箱",
    "件": "件",
    "套": "套",
    "个": "个",
    "包": "包",
}

_NON_PRODUCT_TITLE_TERMS = (
    "粉碎机",
    "破碎机",
    "搅拌机",
    "包装机",
    "输送机",
    "反应釜",
    "生产线",
    "检测仪",
    "分析仪",
    "设备",
    "机械",
    "机器",
    "模具",
)


def normalize_name(value: object) -> str:
    """Normalize a name only for matching; never change the displayed input."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value)).strip().lower()
    return re.sub(r"[\s\-_,，。;；:：()（）\[\]【】/\\]+", "", text)


def strict_product_title_match(title: object, chemical_name: object) -> bool:
    raw_title = unicodedata.normalize("NFKC", str(title or ""))
    raw_name = unicodedata.normalize("NFKC", str(chemical_name or "")).strip()
    normalized_title = normalize_name(title)
    normalized_name = normalize_name(chemical_name)
    if not normalized_name or normalized_name not in normalized_title:
        return False
    if raw_name.isascii() and raw_name.isalnum() and len(raw_name) <= 3:
        if not re.search(
            rf"(?<![A-Za-z0-9]){re.escape(raw_name)}(?![A-Za-z0-9])",
            raw_title,
            re.IGNORECASE,
        ):
            return False
    return not any(
        normalize_name(term) in normalized_title and normalize_name(term) not in normalized_name
        for term in _NON_PRODUCT_TITLE_TERMS
    )


def unique_names_from_csv(csv_path: str, name_col: str) -> list[str]:
    df = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
    if name_col not in df.columns:
        raise ValueError(f"CSV 无该列: {name_col}，现有列：{list(df.columns)}")

    unique: list[str] = []
    seen: set[str] = set()
    for raw in df[name_col].tolist():
        name = str(raw).strip()
        key = normalize_name(name)
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append(name)
    return unique


def normalize_unit(unit: object) -> str:
    raw = unicodedata.normalize("NFKC", str(unit or "")).strip()
    compact = re.sub(r"\s+", "", raw)
    return _UNIT_ALIASES.get(compact.lower(), compact)


def _number_with_wan(token: str) -> float:
    token = token.replace(",", "").strip()
    multiplier = 10000.0 if token.endswith("万") else 1.0
    return float(token.removesuffix("万")) * multiplier


def parse_price_range(price_text: object) -> tuple[float | None, float | None, float | None]:
    """Return representative, low, and high prices from a price or range."""
    text = unicodedata.normalize("NFKC", str(price_text or "")).strip()
    if not text or "面议" in text:
        return None, None, None

    tokens = re.findall(r"\d+(?:,\d{3})*(?:\.\d+)?万?", text)
    if not tokens:
        return None, None, None

    try:
        values = [_number_with_wan(token) for token in tokens[:2]]
    except ValueError:
        return None, None, None

    low = min(values)
    high = max(values)
    representative = (low + high) / 2.0
    return round(representative, 6), round(low, 6), round(high, 6)


def price_to_kg(price: float | None, unit: object) -> float | None:
    """Convert mass-denominated CNY prices to CNY/kg; volume is not inferred."""
    if price is None:
        return None
    normalized = normalize_unit(unit)
    factor = _MASS_FACTORS.get(normalized.lower())
    if factor is None:
        factor = _MASS_FACTORS.get(normalized)
    if factor is None:
        return None
    return round(price / factor, 6)


def aggregate_quotes(
    chemical_name: str,
    source: str,
    quotes: list[dict],
    *,
    scraped_at: str = "",
    empty_status: str = "no_match",
    empty_reason: str = "未找到名称匹配且含有效价格单位的报价",
) -> dict:
    valid_prices = sorted(
        float(q["price_per_kg"])
        for q in quotes
        if q.get("price_per_kg") not in (None, "")
    )
    source_urls = list(
        dict.fromkeys(
            str(q.get("source_url") or q.get("search_url") or "").strip()
            for q in quotes
            if str(q.get("source_url") or q.get("search_url") or "").strip()
        )
    )
    match_methods = list(
        dict.fromkeys(
            str(q.get("match_method") or "").strip()
            for q in quotes
            if str(q.get("match_method") or "").strip()
        )
    )

    if valid_prices:
        status = "matched" if len(valid_prices) >= 3 else "matched_low_sample"
        reason = f"{source}有效质量单价 {len(valid_prices)} 条"
        median = round(statistics.median(valid_prices), 4)
        average = round(statistics.fmean(valid_prices), 4)
        minimum = round(valid_prices[0], 4)
        maximum = round(valid_prices[-1], 4)
    else:
        status = "matched_native_unit_only" if quotes else empty_status
        reason = "匹配到报价，但没有可换算为元/千克的质量单位" if quotes else empty_reason
        median = average = minimum = maximum = ""

    timestamp = scraped_at
    if not timestamp and quotes:
        timestamp = str(quotes[0].get("scraped_at") or "")

    return {
        "chemical_name": chemical_name,
        "median_price_per_kg": median,
        "avg_price_per_kg": average,
        "min_price_per_kg": minimum,
        "max_price_per_kg": maximum,
        "valid_count": len(valid_prices),
        "total_count": len(quotes),
        "unit": "元/千克" if valid_prices else "",
        "scraped_at": timestamp,
        "source": source,
        "source_urls": " | ".join(source_urls),
        "match_status": status,
        "match_reason": reason,
        "match_method": " | ".join(match_methods),
    }


def _atomic_to_csv(df: pd.DataFrame, output_path: str) -> None:
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=str(destination.parent)
    )
    os.close(fd)
    try:
        df.to_csv(temp_path, index=False, encoding="utf-8-sig")
        os.replace(temp_path, destination)
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def write_records(records: Iterable[dict], columns: list[str], output_path: str) -> None:
    rows = list(records)
    _atomic_to_csv(pd.DataFrame(rows, columns=columns), output_path)


def read_summary_files(paths: Iterable[str]) -> list[dict]:
    records: list[dict] = []
    for path in paths:
        summary_path = Path(path)
        if not summary_path.exists() or summary_path.stat().st_size == 0:
            continue
        frame = pd.read_csv(summary_path, dtype=str, keep_default_na=False)
        records.extend(frame.to_dict("records"))
    return records


def _summary_rank(summary: dict) -> tuple[int, int, int]:
    try:
        valid_count = int(float(summary.get("valid_count") or 0))
    except (TypeError, ValueError):
        valid_count = 0
    status = str(summary.get("match_status") or "")
    status_rank = {
        "matched": 4,
        "matched_low_sample": 3,
        "matched_native_unit_only": 2,
        "no_match": 1,
        "request_failed": 0,
    }.get(status, 0)
    source_rank = {"Guidechem": 2, "百度爱采购": 1}.get(
        str(summary.get("source") or ""), 0
    )
    return status_rank, valid_count, source_rank


def best_summaries(summaries: Iterable[dict]) -> dict[str, dict]:
    selected: dict[str, dict] = {}
    for summary in summaries:
        key = normalize_name(summary.get("chemical_name"))
        if not key:
            continue
        current = selected.get(key)
        if current is None or _summary_rank(summary) > _summary_rank(current):
            selected[key] = summary
    return selected


def fill_price_copy(
    input_path: str,
    output_path: str,
    name_col: str,
    summaries: Iterable[dict],
    *,
    overwrite_existing: bool = False,
) -> dict[str, int]:
    source = Path(input_path).resolve()
    destination = Path(output_path).resolve()
    if source == destination:
        raise ValueError("输出文件不能与原始输入文件相同")

    frame = pd.read_csv(source, dtype=str, keep_default_na=False)
    if name_col not in frame.columns:
        raise ValueError(f"CSV 无该列: {name_col}，现有列：{list(frame.columns)}")

    for column in PRICE_COLUMNS + AUDIT_COLUMNS:
        if column not in frame.columns:
            frame[column] = ""

    selected = best_summaries(summaries)
    matched_rows = 0
    preserved_rows = 0
    unmatched_rows = 0

    for index, row in frame.iterrows():
        existing = str(row.get("median_price_per_kg") or "").strip()
        if existing and not overwrite_existing:
            if not str(row.get("价格获取结果") or "").strip():
                frame.at[index, "价格统计口径"] = "原表已有价格"
                frame.at[index, "价格获取结果"] = "已有价格"
                frame.at[index, "未获取原因"] = ""
                frame.at[index, "价格匹配状态"] = "preserved_existing"
                frame.at[index, "价格匹配说明"] = "原行已有价格，未覆盖"
            preserved_rows += 1
            continue

        name = str(row.get(name_col) or "").strip()
        summary = selected.get(normalize_name(name))
        if not summary:
            frame.at[index, "价格获取结果"] = "未获取（无抓取结果）"
            frame.at[index, "未获取原因"] = "没有对应的抓取结果"
            frame.at[index, "价格匹配状态"] = "no_result"
            frame.at[index, "价格匹配说明"] = "没有对应的抓取结果"
            unmatched_rows += 1
            continue

        status = str(summary.get("match_status") or "")
        frame.at[index, "价格匹配状态"] = status
        frame.at[index, "价格匹配说明"] = str(summary.get("match_reason") or "")

        if status not in {"matched", "matched_low_sample"}:
            prior_source = str(row.get("价格来源") or "").strip()
            new_source = str(summary.get("source") or "").strip()
            sources = list(dict.fromkeys(filter(None, [prior_source, new_source])))
            frame.at[index, "价格来源"] = " + ".join(sources)

            prior_urls = str(row.get("价格来源URL") or "").strip()
            new_urls = str(summary.get("source_urls") or "").strip()
            url_groups = list(dict.fromkeys(filter(None, [prior_urls, new_urls])))
            frame.at[index, "价格来源URL"] = " | ".join(url_groups)

            result_labels = {
                "matched_native_unit_only": "未获取（仅非质量单位报价）",
                "request_failed": "未获取（请求失败）",
                "no_match": "未获取（无匹配报价）",
            }
            frame.at[index, "价格获取结果"] = result_labels.get(status, "未获取")
            prior_reason = str(row.get("未获取原因") or "").strip()
            new_reason = str(summary.get("match_reason") or "").strip()
            reasons = list(dict.fromkeys(filter(None, [prior_reason, new_reason])))
            frame.at[index, "未获取原因"] = "；".join(reasons)
            unmatched_rows += 1
            continue

        frame.at[index, "价格来源"] = str(summary.get("source") or "")
        frame.at[index, "价格来源URL"] = str(summary.get("source_urls") or "")
        for column in PRICE_COLUMNS:
            value = summary.get(column, "")
            frame.at[index, column] = "" if value is None else value
        frame.at[index, "价格统计口径"] = "有效质量单价中位数（元/千克）"
        frame.at[index, "价格获取结果"] = (
            "已获取（低样本）" if status == "matched_low_sample" else "已获取"
        )
        frame.at[index, "未获取原因"] = ""
        matched_rows += 1

    _atomic_to_csv(frame, str(destination))
    return {
        "total_rows": len(frame),
        "matched_rows": matched_rows,
        "preserved_rows": preserved_rows,
        "unmatched_rows": unmatched_rows,
    }
