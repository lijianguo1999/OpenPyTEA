"""Read-only import of the supported local price workbooks."""
import hashlib
import math
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
import os

DATA = Path(
    os.getenv("OPENPYTEA_SCENARIOS", Path(__file__).resolve().parents[3] / "finacial_scenerio")
)
BOOKS = {
    "CN": "CN_SCENARIO/co2_materials_electricity_2021_2024_completed-allprovience.xlsx",
    "EU": "EU_SCENARIO/europe_co2_scenarios_2021_2024_all_regions_price_filled_copy.xlsx",
}


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def band(mwh):
    return next(
        (
            code
            for code, cap in zip(
                ("IA", "IB", "IC", "ID", "IE", "IF"), (20, 500, 2000, 20000, 70000, 150000)
            )
            if mwh < cap
        ),
        "IG",
    )


def catalog():
    paths = tuple(DATA / p for p in BOOKS.values())
    return read_catalog(paths, tuple((p.stat().st_mtime_ns, p.stat().st_size) for p in paths))


@lru_cache(maxsize=2)
def read_catalog(paths, _stamp):
    from openpyxl import load_workbook

    prices = defaultdict(list)
    scenarios = {}

    def add(sid, item, value, unit, sheet, row, col, **context):
        if number(value) and value >= 0 and isinstance(unit, str):
            prices[sid].append(
                dict(
                    id=f"{sheet}:{row}:{col}",
                    item=item,
                    value=value,
                    unit=unit,
                    workbook=path.name,
                    dataset=sha,
                    sheet=sheet,
                    row=row,
                    cell=f"{col}{row}",
                    **context,
                )
            )

    def rows(name, start=6):
        return enumerate(book[name].iter_rows(min_row=start, values_only=True), start)

    for library, path in zip(BOOKS, paths):
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            if library == "CN":
                for i, r in rows("价格汇总"):
                    if not r[4] or type(r[6]) is not int:
                        continue
                    sid = f"CN:{r[4]}:{r[6]}"
                    scenarios[sid] = dict(id=sid, library=library, region=r[4], year=r[6])
                    item = "electricity" if r[0] == "电力" else r[1]
                    add(
                        sid,
                        item,
                        r[7],
                        r[8],
                        "价格汇总",
                        i,
                        "H",
                        area=r[5],
                        tariff=r[13],
                        voltage=r[14],
                        consumer=r[12],
                        quality=r[16],
                        basis=r[15],
                        coverage=r[27],
                        missing_months=r[28],
                        specification=r[25],
                        method=r[29],
                        source=r[33],
                    )
            else:
                for i, r in rows("情景总表"):
                    if type(r[3]) is not int:
                        continue
                    sid = f"EU:{r[0]}"
                    scenarios[sid] = dict(
                        id=sid,
                        library=library,
                        region=r[1],
                        year=r[3],
                        fx={"EUR": r[5]},
                        fx_source=f"{path.name} · 情景总表!F{i}",
                        dataset=sha,
                    )
                    for name, idx, col in (("H2", 10, "K"), ("CO2", 11, "L")):
                        add(sid, name, r[idx], "EUR/kg", "情景总表", i, col, quality=r[9])
                for i, r in rows("物料价格明细"):
                    if f"EU:{r[0]}" in scenarios:
                        add(
                            f"EU:{r[0]}",
                            r[4],
                            r[10],
                            r[19],
                            "物料价格明细",
                            i,
                            "K",
                            quality=r[11],
                            specification=r[13],
                            source=r[14],
                            basis=r[15],
                            method=r[16],
                        )
                for i, r in rows("能源半年与年价"):
                    if r[4] == "电力" and f"EU:{r[0]}" in scenarios:
                        add(
                            f"EU:{r[0]}",
                            "electricity",
                            r[11],
                            r[12],
                            "能源半年与年价",
                            i,
                            "L",
                            band=r[5],
                            band_code=r[6],
                            basis=r[13],
                            source=r[18],
                            quality=r[21],
                        )
        finally:
            book.close()
    for key, s in scenarios.items():
        s["price_count"] = sum(r["item"] != "electricity" for r in prices[key])
        s["electricity_count"] = sum(r["item"] == "electricity" for r in prices[key])
    return scenarios, prices
