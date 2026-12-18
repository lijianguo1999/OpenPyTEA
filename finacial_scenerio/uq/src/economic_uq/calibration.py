"""Held-out reference prices and coverage diagnostics. Do not count PPI replicas."""
from collections import defaultdict
from datetime import timedelta, datetime
from statistics import median
from math import log, sqrt
from openpyxl import load_workbook
from .importers import AUX, CN


def daily_prices():
    series = defaultdict(dict)

    def add(key, start, end, price):
        while start <= end:
            if start in series[key]:
                raise ValueError(("duplicate day", key, start))
            series[key][start] = price
            start += timedelta(days=1)

    for source, sheet in [
        (AUX, "2024时段计算"),
        (CN, "补充电价计算"),
    ]:
        b = load_workbook(source, read_only=True, data_only=True)
        try:
            for r in b[sheet].values:
                if source == AUX and isinstance(r[3], datetime):
                    add((r[0], *r[5:8]), r[3], r[4], r[21])
                elif source == CN and isinstance(r[2], datetime):
                    add((r[1], *r[5:8]), r[2], r[3], r[18])
        finally:
            b.close()
    return {k: v for k, v in series.items() if len(v) == 366 and all(t.year == 2024 for t in v)}


def calibrate(prices, cfg):
    provinces = defaultdict(dict)
    eu = defaultdict(dict)
    gaps = set()
    for p in prices:
        d = p["raw"]
        kind = p["source_type"]
        if kind == "provincial" and p["year"] == cfg["anchor_year"]:
            provinces[p["commodity_id"]][p["region_id"]] = (
                p["value"],
                d["锚点报价数"],
            )
        if kind == "eu_power":
            eu[p["year"], p["region_id"]][p["variant"]] = p["value"]
        if kind == "cn_power" and d["2024覆盖率"] < 1:
            gaps.add(d["2024缺失月份"])
    residuals = defaultdict(list)

    def record(key, area, ref, pred):
        residuals[key].append((area, ref, pred, log(ref / pred)))

    for item, group in provinces.items():
        if len(group) < 2:
            continue
        for area, (price, _) in group.items():
            others = [(x, n) for j, (x, n) in group.items() if j != area]
            record(
                "province/" + item,
                area,
                price,
                sum(x * n for x, n in others) / sum(n for x, n in others),
            )
    for (year, area), bands in eu.items():
        if not (bands.get("IF") and bands.get("IG")):
            continue
        other = [
            b
            for (y, c), b in eu.items()
            if y == year and area != c and b.get("IF") and b.get("IG")
        ]
        record(
            f"IG/{year}",
            area,
            bands["IG"],
            bands["IF"] * median(b["IG"] / b["IF"] for b in other),
        )
    for key, days in daily_prices().items():
        for pattern in sorted(gaps):
            missing = set(map(int, pattern.split(",")))
            kept = [p for d, p in days.items() if d.month not in missing]
            record(
                "months/" + pattern,
                "/".join(key),
                sum(days.values()) / len(days),
                sum(kept) / len(kept),
            )
    models = {}
    for k, rows in sorted(residuals.items()):
        n = len(rows)
        typ = k.split("/")[0]
        areas = len({r[0].split("/")[0] for r in rows})
        applied = (typ == "province" and areas >= cfg["min_provinces"]) or (
            typ == "months" and areas >= cfg["min_complete_areas"]
        )
        errors = [abs(p / a - 1) for _, a, p, _ in rows]
        models[k] = dict(
            n=n,
            areas=areas,
            used=applied,
            mdape=median(errors),
            mape=sum(errors) / n,
            log_bias=sum(r[3] for r in rows) / n,
            rmse_log=sqrt(sum(r[3] ** 2 for r in rows) / n),
        )
    return models, residuals
