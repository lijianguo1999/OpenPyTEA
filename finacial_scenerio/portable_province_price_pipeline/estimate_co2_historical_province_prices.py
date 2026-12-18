# -*- coding: utf-8 -*-
"""用省级综合 PPI 回推 CO2 转化材料 2021-2024 年估算价格。"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from aggregate_province_prices import normalize_province


DEFAULT_TARGET = "data/chemicals.csv"
DEFAULT_PROVINCE_STATS = "output/co2_province_prices.csv"
DEFAULT_DETAILS = "output/co2_province_quotes.csv"
DEFAULT_PPI = "output/nbs_provincial_ppi_2021_2024.csv"
NBS_SOURCE_URL = "https://data.stats.gov.cn/dg/website/page.html#/pc/national/fsYearData"


def load_inputs(
    target_path: str,
    province_stats_path: str,
    details_path: str,
    ppi_path: str,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    target = pd.read_csv(target_path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    province_stats = pd.read_csv(province_stats_path, encoding="utf-8-sig")
    details = pd.read_csv(details_path, encoding="utf-8-sig")
    ppi = pd.read_csv(ppi_path, encoding="utf-8-sig")
    if "chemical_name" not in target.columns:
        raise ValueError("目标表缺少列: chemical_name")
    for column in ("category", "role", "source_section", "price_query_note"):
        if column not in target.columns:
            target[column] = ""
    required_ppi = {"province", "province_code", "year", "ppi_index"}
    if not required_ppi.issubset(ppi.columns):
        raise ValueError(f"PPI 表缺少列: {sorted(required_ppi - set(ppi.columns))}")
    ppi["province_short"] = ppi["province"].map(normalize_province)
    ppi["year"] = pd.to_numeric(ppi["year"], errors="raise").astype(int)
    ppi["ppi_index"] = pd.to_numeric(ppi["ppi_index"], errors="coerce")
    if ppi[["province_short", "year"]].duplicated().any():
        raise ValueError("PPI 表存在重复的省份/年份")
    return target, province_stats, details, ppi


def calculate_price_factors(ppi: pd.DataFrame, anchor_year: int = 2024) -> pd.DataFrame:
    """将链式指数转换为以 anchor_year=1 的价格水平系数。"""
    rows: list[dict] = []
    for province, group in ppi.groupby("province_short", sort=True):
        index_by_year = group.set_index("year")["ppi_index"].to_dict()
        years = sorted(index_by_year)
        if anchor_year not in years:
            continue
        for year in years:
            if year > anchor_year:
                continue
            factor = 1.0
            missing: list[int] = []
            for next_year in range(year + 1, anchor_year + 1):
                value = index_by_year.get(next_year)
                if value is None or not np.isfinite(value) or value <= 0:
                    missing.append(next_year)
                else:
                    factor *= 100.0 / float(value)
            rows.append({
                "province_short": province,
                "year": year,
                "ppi_index": index_by_year[year],
                "price_factor_to_anchor": np.nan if missing else factor,
                "factor_status": "缺少链式指数" if missing else "可计算",
            })
    return pd.DataFrame(rows)


def build_national_anchors(details: pd.DataFrame) -> pd.DataFrame:
    work = details.copy()
    work["price_per_kg"] = pd.to_numeric(work["price_per_kg"], errors="coerce")
    work = work[work["price_per_kg"].gt(0) & np.isfinite(work["price_per_kg"])].copy()
    rows: list[dict] = []
    for chemical_name, group in work.groupby("chemical_name", sort=False):
        prices = group["price_per_kg"].astype(float)
        rows.append({
            "chemical_name": chemical_name,
            "median": float(prices.median()),
            "average": float(prices.mean()),
            "minimum": float(prices.min()),
            "maximum": float(prices.max()),
            "valid_count": int(len(group)),
            "supplier_count": int(group["supplier"].replace("", np.nan).nunique()),
            "spec_count": int(group["spec"].replace("", np.nan).nunique()),
            "matched_name": "、".join(sorted(set(group["matched_name"].dropna().astype(str)))),
            "latest_scraped_at": max(group["scraped_at"].dropna().astype(str), default=""),
            "source_urls": " | ".join(dict.fromkeys(group["source_url"].dropna().astype(str))),
        })
    return pd.DataFrame(rows).set_index("chemical_name") if rows else pd.DataFrame()


def build_estimates(
    target: pd.DataFrame,
    province_stats: pd.DataFrame,
    details: pd.DataFrame,
    ppi: pd.DataFrame,
    anchor_year: int = 2024,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    factors = calculate_price_factors(ppi, anchor_year=anchor_year)
    national = build_national_anchors(details)
    province_stats = province_stats.copy()
    province_stats["province"] = province_stats["province"].map(normalize_province)
    province_lookup = province_stats.set_index(["chemical_name", "province"])

    estimate_rows: list[dict] = []
    for target_row in target.to_dict("records"):
        chemical = target_row["chemical_name"].strip()
        for factor_row in factors.to_dict("records"):
            province = factor_row["province_short"]
            province_key = (chemical, province)
            if province_key in province_lookup.index:
                anchor = province_lookup.loc[province_key]
                if isinstance(anchor, pd.DataFrame):
                    anchor = anchor.iloc[0]
                anchor_values = {
                    "median": anchor.get("median_price_per_kg"),
                    "average": anchor.get("avg_price_per_kg"),
                    "minimum": anchor.get("min_price_per_kg"),
                    "maximum": anchor.get("max_price_per_kg"),
                    "valid_count": anchor.get("valid_count", 0),
                    "supplier_count": anchor.get("supplier_count", 0),
                    "spec_count": anchor.get("spec_count", 0),
                    "matched_name": anchor.get("matched_name", ""),
                    "latest_scraped_at": anchor.get("latest_scraped_at", ""),
                    "source_urls": anchor.get("source_urls", ""),
                }
                anchor_type = "省级当前报价锚点"
            elif not national.empty and chemical in national.index:
                anchor_values = national.loc[chemical].to_dict()
                anchor_type = "全国当前报价中位数替代"
            else:
                anchor_values = {
                    "median": np.nan, "average": np.nan, "minimum": np.nan,
                    "maximum": np.nan, "valid_count": 0, "supplier_count": 0,
                    "spec_count": 0, "matched_name": "", "latest_scraped_at": "",
                    "source_urls": "",
                }
                anchor_type = "缺少价格锚点"

            factor = factor_row["price_factor_to_anchor"]
            anchor_median = pd.to_numeric(anchor_values["median"], errors="coerce")
            estimate_status = "可估算"
            if pd.isna(anchor_median):
                estimate_status = "缺少价格锚点"
            elif pd.isna(factor):
                estimate_status = "缺少PPI链式指数"

            valid_count = int(pd.to_numeric(anchor_values["valid_count"], errors="coerce") or 0)
            if estimate_status != "可估算":
                quality = "不可估算"
            elif anchor_type == "省级当前报价锚点" and valid_count >= 3:
                quality = "中"
            else:
                quality = "低"

            def adjusted(key: str) -> float | None:
                value = pd.to_numeric(anchor_values[key], errors="coerce")
                if estimate_status != "可估算" or pd.isna(value):
                    return None
                return round(float(value) * float(factor), 4)

            estimate_rows.append({
                "chemical_name": chemical,
                "matched_name": anchor_values["matched_name"],
                "category": target_row.get("category", ""),
                "role": target_row.get("role", ""),
                "source_section": target_row.get("source_section", ""),
                "price_query_note": target_row.get("price_query_note", ""),
                "province": province,
                "year": int(factor_row["year"]),
                "estimated_median_price_per_kg": adjusted("median"),
                "estimated_avg_price_per_kg": adjusted("average"),
                "estimated_min_price_per_kg": adjusted("minimum"),
                "estimated_max_price_per_kg": adjusted("maximum"),
                "price_unit": "元/千克",
                "anchor_median_price_per_kg": None if pd.isna(anchor_median) else round(float(anchor_median), 4),
                "anchor_type": anchor_type,
                "anchor_quote_count": valid_count,
                "anchor_supplier_count": int(pd.to_numeric(anchor_values["supplier_count"], errors="coerce") or 0),
                "anchor_spec_count": int(pd.to_numeric(anchor_values["spec_count"], errors="coerce") or 0),
                "anchor_observed_at": anchor_values["latest_scraped_at"],
                "index_anchor_year": anchor_year,
                "ppi_index": factor_row["ppi_index"],
                "ppi_index_basis": "上年=100",
                "price_factor_to_anchor": None if pd.isna(factor) else round(float(factor), 8),
                "ppi_scope": "省级综合工业生产者出厂价格指数",
                "industry_ppi_status": "国家统计局分省年度表无分行业PPI，使用省级综合PPI",
                "estimate_status": estimate_status,
                "estimate_quality": quality,
                "estimate_method": "以当前生意社报价作价格锚点，按省级链式PPI归一至2024并回推；非历史实价",
                "price_source": "生意社报价中心",
                "ppi_source": "国家统计局国家数据",
                "ppi_source_url": NBS_SOURCE_URL,
                "price_source_urls": anchor_values["source_urls"],
            })

    estimates = pd.DataFrame(estimate_rows).sort_values(
        ["chemical_name", "province", "year"], kind="stable"
    ).reset_index(drop=True)
    coverage = estimates.groupby("chemical_name", sort=False).agg(
        estimated_rows=("estimate_status", lambda x: int((x == "可估算").sum())),
        provinces_with_estimates=("province", lambda x: int(x[estimates.loc[x.index, "estimate_status"].eq("可估算")].nunique())),
        total_rows=("year", "size"),
    ).reset_index()
    coverage = target[["chemical_name", "category", "role", "source_section"]].merge(
        coverage, on="chemical_name", how="left"
    )
    coverage["coverage_status"] = coverage["estimated_rows"].map(
        lambda count: "可生成PPI估算" if count else "缺少价格锚点"
    )
    return estimates, coverage


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="生成 CO2 转化材料 2021-2024 省级 PPI 估算价")
    parser.add_argument("--target", default=DEFAULT_TARGET)
    parser.add_argument("--province-stats", default=DEFAULT_PROVINCE_STATS)
    parser.add_argument("--details", default=DEFAULT_DETAILS)
    parser.add_argument("--ppi", default=DEFAULT_PPI)
    parser.add_argument("--anchor-year", type=int, default=2024)
    parser.add_argument(
        "--output",
        default="output/co2_province_prices_2021_2024_ppi_estimated.csv",
    )
    parser.add_argument(
        "--coverage-output",
        default="output/co2_province_prices_2021_2024_coverage.csv",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    inputs = load_inputs(args.target, args.province_stats, args.details, args.ppi)
    estimates, coverage = build_estimates(*inputs, anchor_year=args.anchor_year)
    for file_name in (args.output, args.coverage_output):
        Path(file_name).parent.mkdir(parents=True, exist_ok=True)
    estimates.to_csv(args.output, index=False, encoding="utf-8-sig")
    coverage.to_csv(args.coverage_output, index=False, encoding="utf-8-sig")
    print({
        "chemicals": int(estimates["chemical_name"].nunique()),
        "provinces": int(estimates["province"].nunique()),
        "years": sorted(estimates["year"].unique().tolist()),
        "rows": len(estimates),
        "estimated_rows": int(estimates["estimate_status"].eq("可估算").sum()),
        "unavailable_rows": int(estimates["estimate_status"].ne("可估算").sum()),
    })


if __name__ == "__main__":
    main()
