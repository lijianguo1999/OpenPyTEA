# -*- coding: utf-8 -*-
"""下载国家统计局分省年度工业生产者出厂价格指数。

数据口径为“工业生产者出厂价格指数（上年=100）”。国家统计局当前公开的
分省年度表只提供综合指数，没有省级分行业拆分。
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd
import requests


NBS_BASE = "https://data.stats.gov.cn"
NBS_PAGE = f"{NBS_BASE}/dg/website/page.html#/pc/national/fsYearData"
NBS_API = f"{NBS_BASE}/dg/website/publicrelease/web/external"
PPI_CATALOG_ID = "445cf3151d604dd1bce05199a694dc6c"
PPI_INDICATOR_ID = "b76cdd73648f466198b90842e7a1e6e9"
REGION_CATALOG_ID = "a10dceae75d245008bf4b9a0e6fe1d55"
ROOT_ID = "c4d82af16c3d4f0cb4f09d4af7d5888e"
SOURCE_URL = NBS_PAGE


def _headers() -> dict[str, str]:
    return {
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/json",
        "Origin": NBS_BASE,
        "Referer": NBS_PAGE,
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/138.0.0.0 Safari/537.36"
        ),
    }


def _get_json(session: requests.Session, path: str, params: dict) -> dict:
    response = session.get(
        f"{NBS_API}/{path}", params=params, headers=_headers(), timeout=30
    )
    response.raise_for_status()
    payload = response.json()
    if not payload.get("success"):
        raise RuntimeError(f"国家统计局接口返回失败: {payload}")
    return payload


def fetch_provincial_ppi(start_year: int = 2021, end_year: int = 2024) -> pd.DataFrame:
    if start_year > end_year:
        raise ValueError("start_year 不能晚于 end_year")

    session = requests.Session()
    session.get(NBS_PAGE, headers=_headers(), timeout=30)
    regions_payload = _get_json(
        session,
        "getDasByDaCatalogId",
        {"daCid": REGION_CATALOG_ID},
    )
    regions = [
        {"text": item["show_name"], "value": item["name_value"]}
        for item in regions_payload.get("data", [])
    ]
    if len(regions) != 31:
        raise RuntimeError(f"预期 31 个省级地区，实际获得 {len(regions)} 个")

    response = session.post(
        f"{NBS_API}/stream/esData",
        json={
            "cid": PPI_CATALOG_ID,
            "indicatorIds": [PPI_INDICATOR_ID],
            "daCatalogId": "",
            "das": regions,
            "showType": 3,
            "rootId": ROOT_ID,
            "dts": [f"{start_year}YY-{end_year}YY"],
        },
        headers=_headers(),
        timeout=60,
    )
    response.raise_for_status()
    payload = response.json()
    if not payload.get("success"):
        raise RuntimeError(f"国家统计局接口返回失败: {payload}")

    rows: list[dict] = []
    for period in payload.get("data", []):
        year = int(str(period["code"])[:4])
        for item in period.get("values", []):
            value = pd.to_numeric(item.get("value"), errors="coerce")
            rows.append({
                "province": item.get("area", ""),
                "province_code": item.get("areaCode", ""),
                "year": year,
                "ppi_index": value,
                "index_basis": "上年=100",
                "indicator": "工业生产者出厂价格指数",
                "ppi_scope": "省级综合PPI",
                "source": "国家统计局国家数据",
                "source_url": SOURCE_URL,
            })

    result = pd.DataFrame(rows)
    result = result.dropna(subset=["ppi_index"])
    result = result.sort_values(["province_code", "year"], kind="stable")
    expected = 31 * (end_year - start_year + 1)
    if len(result) != expected:
        raise RuntimeError(f"预期 {expected} 条 PPI，实际获得 {len(result)} 条")
    return result.reset_index(drop=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="下载国家统计局分省年度 PPI")
    parser.add_argument("--start-year", type=int, default=2021)
    parser.add_argument("--end-year", type=int, default=2024)
    parser.add_argument(
        "--output",
        default="output/nbs_provincial_ppi_2021_2024.csv",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = fetch_provincial_ppi(args.start_year, args.end_year)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(output, index=False, encoding="utf-8-sig")
    print({
        "years": sorted(result["year"].unique().tolist()),
        "provinces": int(result["province"].nunique()),
        "records": len(result),
        "output": str(output),
    })


if __name__ == "__main__":
    main()
