# -*- coding: utf-8 -*-
"""为 CO2 转化材料清单生成省级报价统计。"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

import pandas as pd

from aggregate_province_prices import normalize_province


DEFAULT_TARGET = "data/chemicals.csv"
DEFAULT_QUOTE_FILES = (
    "output/100ppi/quotes.csv",
    "data/alias_quotes.csv",
)

# 只使用化学意义明确或行业通用的同义名称。具体物态/形态仍保留在匹配名称中。
ALIAS_TO_TARGET = {
    "液体二氧化碳": "CO2",
    "氢氧化钾": "KOH",
    "火碱": "NaOH",
    "一乙醇胺": "乙醇胺",
    "N-甲基二乙醇胺": "甲基二乙醇胺",
    "液氨": "氨",
    "维生素C": "抗坏血酸",
    "氧化钙（生石灰）": "氧化钙",
    "沸石颗粒": "沸石",
    "醋酸乙烯(VAM)": "醋酸乙烯酯",
    "白银": "银",
    "铁粉": "铁",
}

METADATA_COLUMNS = (
    "category",
    "role",
    "source_section",
    "price_query_note",
)

DETAIL_COLUMNS = (
    "chemical_name",
    "matched_name",
    "match_type",
    *METADATA_COLUMNS,
    "province",
    "region",
    "price_per_kg",
    "supplier",
    "title",
    "spec",
    "brand_origin",
    "quote_type",
    "price_raw",
    "unit",
    "source",
    "source_url",
    "scraped_at",
    "published_at",
)


def load_target(path: str | Path) -> pd.DataFrame:
    target = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    if "chemical_name" not in target.columns:
        raise ValueError(f"目标文件缺少 chemical_name 列: {path}")
    target["chemical_name"] = target["chemical_name"].astype(str).str.strip()
    if target["chemical_name"].duplicated().any():
        duplicates = target.loc[target["chemical_name"].duplicated(), "chemical_name"].tolist()
        raise ValueError(f"目标文件 chemical_name 存在重复值: {duplicates}")
    return target


def load_target_quotes(target: pd.DataFrame, paths: list[str]) -> pd.DataFrame:
    target_names = set(target["chemical_name"])
    metadata = target.set_index("chemical_name")
    frames: list[pd.DataFrame] = []
    for file_name in paths:
        path = Path(file_name)
        if not path.exists() or path.stat().st_size == 0:
            continue
        frame = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
        required = {"chemical_name", "region", "price_per_kg", "source"}
        if not required.issubset(frame.columns):
            raise ValueError(f"报价文件缺少列 {sorted(required - set(frame.columns))}: {path}")
        frames.append(frame)
    if not frames:
        return pd.DataFrame(columns=DETAIL_COLUMNS)

    quotes = pd.concat(frames, ignore_index=True, sort=False).fillna("")
    quotes["matched_name"] = quotes["chemical_name"].astype(str).str.strip()
    quotes["chemical_name"] = quotes["matched_name"].map(
        lambda name: ALIAS_TO_TARGET.get(name, name)
    )
    quotes = quotes[quotes["chemical_name"].isin(target_names)].copy()
    quotes["match_type"] = quotes.apply(
        lambda row: "直接匹配" if row["chemical_name"] == row["matched_name"] else "别名匹配",
        axis=1,
    )
    quotes["province"] = quotes["region"].map(normalize_province)
    quotes["price_per_kg"] = pd.to_numeric(quotes["price_per_kg"], errors="coerce")
    quotes = quotes[
        quotes["province"].ne("")
        & quotes["price_per_kg"].notna()
        & quotes["price_per_kg"].map(lambda value: math.isfinite(value) and value > 0)
    ].copy()

    for column in METADATA_COLUMNS:
        values = metadata[column] if column in metadata.columns else pd.Series(dtype=str)
        quotes[column] = quotes["chemical_name"].map(values).fillna("")
    for column in DETAIL_COLUMNS:
        if column not in quotes.columns:
            quotes[column] = ""

    dedup_columns = [
        "chemical_name",
        "matched_name",
        "province",
        "supplier",
        "spec",
        "price_per_kg",
    ]
    quotes = quotes.drop_duplicates(subset=dedup_columns, keep="first")
    return quotes.loc[:, DETAIL_COLUMNS].sort_values(
        ["chemical_name", "province", "matched_name", "supplier"], kind="stable"
    ).reset_index(drop=True)


def aggregate_quotes(quotes: pd.DataFrame) -> pd.DataFrame:
    columns = [
        "chemical_name",
        "matched_name",
        "match_type",
        *METADATA_COLUMNS,
        "province",
        "median_price_per_kg",
        "avg_price_per_kg",
        "min_price_per_kg",
        "max_price_per_kg",
        "valid_count",
        "supplier_count",
        "spec_count",
        "sample_status",
        "region_basis",
        "source",
        "latest_scraped_at",
        "source_urls",
    ]
    rows: list[dict] = []
    for (chemical_name, province), group in quotes.groupby(
        ["chemical_name", "province"], sort=True
    ):
        prices = group["price_per_kg"].astype(float)
        matched_names = sorted(set(group["matched_name"].astype(str)))
        match_types = sorted(set(group["match_type"].astype(str)))
        suppliers = {value.strip() for value in group["supplier"].astype(str) if value.strip()}
        specs = {value.strip() for value in group["spec"].astype(str) if value.strip()}
        sources = sorted({value.strip() for value in group["source"].astype(str) if value.strip()})
        timestamps = [value.strip() for value in group["scraped_at"].astype(str) if value.strip()]
        urls = list(dict.fromkeys(
            value.strip() for value in group["source_url"].astype(str) if value.strip()
        ))
        row = group.iloc[0]
        count = len(group)
        rows.append({
            "chemical_name": chemical_name,
            "matched_name": "、".join(matched_names),
            "match_type": "、".join(match_types),
            **{column: row.get(column, "") for column in METADATA_COLUMNS},
            "province": province,
            "median_price_per_kg": round(float(prices.median()), 4),
            "avg_price_per_kg": round(float(prices.mean()), 4),
            "min_price_per_kg": round(float(prices.min()), 4),
            "max_price_per_kg": round(float(prices.max()), 4),
            "valid_count": count,
            "supplier_count": len(suppliers),
            "spec_count": len(specs),
            "sample_status": "可统计" if count >= 3 else "低样本",
            "region_basis": "生意社报价交货地",
            "source": "、".join(sources),
            "latest_scraped_at": max(timestamps) if timestamps else "",
            "source_urls": " | ".join(urls),
        })
    result = pd.DataFrame(rows, columns=columns)
    if result.empty:
        return result
    return result.sort_values(
        ["chemical_name", "province"], kind="stable"
    ).reset_index(drop=True)


def build_coverage(target: pd.DataFrame, quotes: pd.DataFrame) -> pd.DataFrame:
    quote_counts = quotes.groupby("chemical_name").size()
    province_counts = quotes.groupby("chemical_name")["province"].nunique()
    matched_names = quotes.groupby("chemical_name")["matched_name"].agg(
        lambda values: "、".join(sorted(set(values)))
    )
    coverage = target.copy()
    coverage["province_count"] = coverage["chemical_name"].map(province_counts).fillna(0).astype(int)
    coverage["valid_quote_count"] = coverage["chemical_name"].map(quote_counts).fillna(0).astype(int)
    coverage["matched_name"] = coverage["chemical_name"].map(matched_names).fillna("")
    coverage["province_price_status"] = coverage["valid_quote_count"].map(
        lambda count: "已获取省级报价" if count else "未获取省级报价"
    )
    return coverage


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="生成 CO2 转化材料省级报价统计")
    parser.add_argument("--target", default=DEFAULT_TARGET, help="目标化学品清单 CSV")
    parser.add_argument("--quotes", action="append", default=[], help="生意社报价明细，可重复")
    parser.add_argument(
        "--stats-output",
        default="output/co2_province_prices.csv",
    )
    parser.add_argument(
        "--details-output",
        default="output/co2_province_quotes.csv",
    )
    parser.add_argument(
        "--coverage-output",
        default="output/co2_province_coverage.csv",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    target = load_target(args.target)
    quotes = load_target_quotes(target, args.quotes or list(DEFAULT_QUOTE_FILES))
    stats = aggregate_quotes(quotes)
    coverage = build_coverage(target, quotes)
    for path in (args.stats_output, args.details_output, args.coverage_output):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    stats.to_csv(args.stats_output, index=False, encoding="utf-8-sig")
    quotes.to_csv(args.details_output, index=False, encoding="utf-8-sig")
    coverage.to_csv(args.coverage_output, index=False, encoding="utf-8-sig")
    print({
        "target_chemicals": len(target),
        "covered_chemicals": int(coverage["valid_quote_count"].gt(0).sum()),
        "uncovered_chemicals": int(coverage["valid_quote_count"].eq(0).sum()),
        "provinces": int(quotes["province"].nunique()),
        "deduplicated_quotes": len(quotes),
        "province_price_groups": len(stats),
        "statistical_groups": int(stats["sample_status"].eq("可统计").sum()),
        "low_sample_groups": int(stats["sample_status"].eq("低样本").sum()),
    })


if __name__ == "__main__":
    main()
