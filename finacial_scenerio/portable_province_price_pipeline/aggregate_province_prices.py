# -*- coding: utf-8 -*-
"""按省份汇总可追溯的化学品报价。

统计只使用存在省份且能够换算为元/千克的报价。同一来源中，相同化学品、
省份、供应商、规格和价格的重复记录只计一次，避免连续发布的相同报价放大权重。
"""

from __future__ import annotations

import argparse
import math
import re
from pathlib import Path

import pandas as pd


DEFAULT_INPUTS = (
    "output/100ppi/quotes.csv",
)

TARGET_TABLES: tuple[tuple[str, str], ...] = ()

PROVINCES = (
    "北京", "天津", "上海", "重庆", "河北", "山西", "辽宁", "吉林", "黑龙江",
    "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南",
    "广东", "海南", "四川", "贵州", "云南", "陕西", "甘肃", "青海", "内蒙古",
    "广西", "西藏", "宁夏", "新疆", "香港", "澳门", "台湾",
)

MAJOR_INDUSTRIAL_REGIONS = {
    "山东", "江苏", "广东", "浙江", "河北", "河南", "安徽", "福建", "湖北",
    "四川", "辽宁", "陕西", "上海", "天津", "重庆",
}

DETAIL_COLUMNS = (
    "chemical_name", "province", "region", "region_type", "price_per_kg", "source",
    "supplier", "title", "spec", "price_raw", "unit", "source_url", "scraped_at",
    "published_at", "datasets",
)


def normalize_province(region: object) -> str:
    text = re.sub(r"\s+", "", str(region or ""))
    if not text:
        return ""
    for province in PROVINCES:
        if province in text:
            return province
    return ""


def region_type(source: object) -> str:
    return "交货地" if str(source).strip() == "生意社报价中心" else "供应商或页面地区"


def _target_name_map() -> dict[str, set[str]]:
    mapping: dict[str, set[str]] = {}
    for label, file_name in TARGET_TABLES:
        path = Path(file_name)
        if not path.exists():
            continue
        frame = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
        if "聚类标准名称" not in frame.columns:
            continue
        for value in frame["聚类标准名称"]:
            name = str(value).strip()
            if name:
                mapping.setdefault(name, set()).add(label)
    return mapping


def load_quotes(paths: list[str]) -> pd.DataFrame:
    target_map = _target_name_map()
    frames: list[pd.DataFrame] = []
    for file_name in paths:
        path = Path(file_name)
        if not path.exists() or path.stat().st_size == 0:
            continue
        frame = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
        required = {"chemical_name", "price_per_kg", "region", "source"}
        if not required.issubset(frame.columns):
            continue
        # 生意社测试批次还包含非助剂品种，只采用目标价格表中出现的名称。
        if target_map and str(frame["source"].iloc[0] if len(frame) else "") == "生意社报价中心":
            frame = frame[frame["chemical_name"].isin(target_map)]
        frames.append(frame)

    if not frames:
        return pd.DataFrame(columns=DETAIL_COLUMNS)

    quotes = pd.concat(frames, ignore_index=True, sort=False).fillna("")
    quotes["chemical_name"] = quotes["chemical_name"].astype(str).str.strip()
    quotes["province"] = quotes["region"].map(normalize_province)
    quotes["price_per_kg"] = pd.to_numeric(quotes["price_per_kg"], errors="coerce")
    quotes = quotes[
        quotes["chemical_name"].ne("")
        & quotes["province"].ne("")
        & quotes["price_per_kg"].notna()
        & quotes["price_per_kg"].map(lambda value: math.isfinite(value) and value > 0)
    ].copy()
    quotes["region_type"] = quotes["source"].map(region_type)
    quotes["datasets"] = quotes["chemical_name"].map(
        lambda name: "、".join(sorted(target_map.get(name, set())))
    )
    for column in DETAIL_COLUMNS:
        if column not in quotes.columns:
            quotes[column] = ""

    dedup_columns = [
        "chemical_name", "province", "source", "supplier", "spec", "price_per_kg"
    ]
    quotes = quotes.drop_duplicates(subset=dedup_columns, keep="first")
    return quotes.loc[:, DETAIL_COLUMNS].sort_values(
        ["province", "chemical_name", "source", "supplier"], kind="stable"
    ).reset_index(drop=True)


def aggregate_by_province(quotes: pd.DataFrame) -> pd.DataFrame:
    columns = [
        "化学品名称", "省份", "主要工业省份", "中位价（元/千克）", "平均价（元/千克）",
        "最低价（元/千克）", "最高价（元/千克）", "有效报价数", "供应商数",
        "来源数", "样本状态", "地区口径", "数据来源", "所属数据集", "最近抓取时间",
        "来源链接",
    ]
    rows: list[dict] = []
    for (chemical_name, province), group in quotes.groupby(
        ["chemical_name", "province"], sort=True
    ):
        prices = group["price_per_kg"].astype(float)
        suppliers = {value.strip() for value in group["supplier"].astype(str) if value.strip()}
        sources = sorted({value.strip() for value in group["source"].astype(str) if value.strip()})
        types = sorted({value.strip() for value in group["region_type"].astype(str) if value.strip()})
        datasets = sorted({value for value in group["datasets"].astype(str) if value})
        timestamps = [value.strip() for value in group["scraped_at"].astype(str) if value.strip()]
        urls = list(dict.fromkeys(
            value.strip() for value in group["source_url"].astype(str) if value.strip()
        ))
        count = len(group)
        rows.append({
            "化学品名称": chemical_name,
            "省份": province,
            "主要工业省份": "是" if province in MAJOR_INDUSTRIAL_REGIONS else "否",
            "中位价（元/千克）": round(float(prices.median()), 4),
            "平均价（元/千克）": round(float(prices.mean()), 4),
            "最低价（元/千克）": round(float(prices.min()), 4),
            "最高价（元/千克）": round(float(prices.max()), 4),
            "有效报价数": count,
            "供应商数": len(suppliers),
            "来源数": len(sources),
            "样本状态": "可统计" if count >= 3 else "低样本",
            "地区口径": "、".join(types),
            "数据来源": "、".join(sources),
            "所属数据集": "、".join(datasets),
            "最近抓取时间": max(timestamps) if timestamps else "",
            "来源链接": " | ".join(urls),
        })
    result = pd.DataFrame(rows, columns=columns)
    if result.empty:
        return result
    return result.sort_values(
        ["主要工业省份", "省份", "化学品名称"],
        ascending=[False, True, True],
        kind="stable",
    ).reset_index(drop=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="按省份统计化学品报价")
    parser.add_argument("--input", action="append", default=[], help="报价明细 CSV，可重复")
    parser.add_argument(
        "--stats-output",
        default="output/province_prices.csv",
        help="省份统计 CSV",
    )
    parser.add_argument(
        "--details-output",
        default="output/province_quotes.csv",
        help="参与统计的去重报价明细 CSV",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    quotes = load_quotes(args.input or list(DEFAULT_INPUTS))
    stats = aggregate_by_province(quotes)
    stats_path = Path(args.stats_output)
    details_path = Path(args.details_output)
    stats_path.parent.mkdir(parents=True, exist_ok=True)
    details_path.parent.mkdir(parents=True, exist_ok=True)
    stats.to_csv(stats_path, index=False, encoding="utf-8-sig")
    quotes.to_csv(details_path, index=False, encoding="utf-8-sig")
    print(
        {
            "有效去重报价": len(quotes),
            "化学品数": int(stats["化学品名称"].nunique()) if not stats.empty else 0,
            "省份数": int(stats["省份"].nunique()) if not stats.empty else 0,
            "省份价格组合数": len(stats),
            "可统计组合数": int(stats["样本状态"].eq("可统计").sum()) if not stats.empty else 0,
            "低样本组合数": int(stats["样本状态"].eq("低样本").sum()) if not stats.empty else 0,
        }
    )


if __name__ == "__main__":
    main()
