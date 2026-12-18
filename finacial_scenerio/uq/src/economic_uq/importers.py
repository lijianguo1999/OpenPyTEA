"""Import the two source workbooks without changing their cells."""
from pathlib import Path
import hashlib
import json
import math
from openpyxl import load_workbook

HOME = Path(__file__).resolve().parents[2]
CN = HOME.parent / "CN_SCENARIO/co2_materials_electricity_2021_2024_completed-allprovience.xlsx"
EU = (
    HOME.parent
    / "EU_SCENARIO/europe_co2_scenarios_2021_2024_all_regions_price_filled_copy.xlsx"
)
AUX = HOME.parent / "electricity_price/regional_electricity_2021_2024.xlsx"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def encode(data):
    return json.dumps(
        data,
        ensure_ascii=False,
        default=str,
        allow_nan=False,
        sort_keys=True,
    )


def rows(book, sheet):
    it = book[sheet].iter_rows(min_row=5, values_only=True)
    headers = next(it)
    for i, r in enumerate(it, 6):
        yield i, r, {h: v for h, v in zip(headers, r) if h and v is not None}


def read(mapping):
    scenarios = {}
    data = []

    def add(
        region,
        year,
        name,
        kind,
        sheet,
        col,
        i,
        value,
        unit,
        raw,
        variant="",
    ):
        if value is None:
            return
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError((sheet, i, value))
        item = mapping["commodities"][name]
        currency, denom = unit.split("/")
        pid = f"{region}-{year}-{kind}-{col}{i}"
        data.append(
            dict(
                price_id=pid,
                region_id=region,
                year=year,
                commodity_id=item,
                commodity_name=name,
                source_type=kind,
                value=value,
                currency=currency,
                unit=denom,
                variant=variant,
                workbook=bookpath.name,
                sheet=sheet,
                cell=f"{col}{i}",
                raw=raw,
            )
        )

    bookpath = CN
    b = load_workbook(CN, read_only=True, data_only=True)
    try:
        for i, r, d in rows(b, "价格汇总"):
            reg = "CN-" + mapping["regions"][r[4]]
            year = r[6]
            scenarios[reg, year] = (
                r[4],
                f"CN:{r[4]}:{year}",
                None,
            )
            if r[0] == "电力":
                name, kind = "电力", "cn_power"
                variant = "/".join(str(r[j] or "") for j in (5, 12, 13, 14))
            else:
                kind = {
                    "省级当前报价锚点": "provincial",
                    "全国当前报价中位数替代": "national",
                }[r[17]]
                name = "液体二氧化碳" if r[1] == "CO2" and r[2] == "液体二氧化碳" else r[1]
                variant = r[2] or ""
            add(
                reg,
                year,
                name,
                kind,
                "价格汇总",
                "H",
                i,
                r[7],
                r[8],
                d,
                variant,
            )
    finally:
        b.close()
    bookpath = EU
    b = load_workbook(EU, read_only=True, data_only=True)
    try:
        idx = {f"指数估算依据!O{i}": d for i, r, d in rows(b, "指数估算依据")}
        for i, r, d in rows(b, "情景总表"):
            reg = "EU-" + r[2]
            scenarios[reg, r[3]] = (
                r[1],
                "EU:" + r[0],
                r[5],
            )
            for name, c, j in [
                ("H2", "K", 10),
                ("CO2", "L", 11),
            ]:
                add(
                    reg,
                    r[3],
                    name,
                    "external",
                    "情景总表",
                    c,
                    i,
                    r[j],
                    "EUR/kg",
                    d,
                )
        gas = {}
        for i, r, d in rows(b, "能源半年与年价"):
            if r[4] == "电力":
                add(
                    "EU-" + r[2],
                    r[3],
                    "电力",
                    "eu_power",
                    "能源半年与年价",
                    "L",
                    i,
                    r[11],
                    r[12],
                    d,
                    r[5],
                )
            else:
                gas[r[0]] = d
        for i, r, d in rows(b, "物料价格明细"):
            if r[10] is None:
                continue
            kind = {
                "年度进口分类代理": "imports",
                "指数估算": "index",
                "半年时间加权年价": "eu_gas",
            }[r[11]]
            if kind == "index":
                ref = idx[r[16]]
                if (ref["情景ID"], ref["化学品"]) != (
                    r[0],
                    r[4],
                ):
                    raise ValueError(r[16])
                d["指数依据"] = ref
            if kind == "eu_gas":
                d["能源依据"] = gas[r[0]]
            add(
                "EU-" + r[2],
                r[3],
                r[4],
                kind,
                "物料价格明细",
                "K",
                i,
                r[10],
                r[19],
                d,
                str(r[12] or ""),
            )
    finally:
        b.close()
    return scenarios, data
