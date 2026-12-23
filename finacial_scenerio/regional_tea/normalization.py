"""地区计算专用的基年证据、指数和产品单位。原始论文包不回写。"""
import csv
import json
import math
import re
from pathlib import Path
from statistics import pstdev

from finacial_scenerio.unit_adapter import units_per_tonne
from . import ROOT

# 旧包只有 conversion_basis。只识别明确否定统一运营基年的表述，
# 不从文献引用年、网页访问日期或并列的多个年份中挑选报价年。
MIXED_OPERATING_YEARS = re.compile(
    r"(?:OPEX|运行(?:价格|费用|报价)|运营(?:价格|费用|报价))[^。；]{0,45}"
    r"(?:并非全部|不同年份|年份不同|未(?:明确|全部)?统一|没有统一平减|是否统一.{0,10}未明确|不假称全部)"
    r"|(?:报价|单价)按原(?:值|文)保留[^。；]{0,30}(?:未逐项明确|未另行假定其逐项通胀)"
    r"|单价原样保留[^。；]{0,30}未明确的逐项基年",
    re.I,
)

with Path(__file__).with_name("fred_annual.csv").open(encoding="utf-8") as stream:
    _annual = list(csv.DictReader(stream))
CPI = {int(r["year"]): float(r["cpi_u"]) for r in _annual}
FX = {("EUR", int(r["year"])): float(r["usd_per_eur"]) for r in _annual}
with (ROOT / "src/openpytea/data/cepci_values.csv").open() as stream:
    CEPCI = {int(r["year"]): float(r["cepci"]) for r in csv.DictReader(stream)}


def publication(case, parameters):
    """旧包只提取明确的发表年语句或标准正文名，避免误取文献引用、成本年。"""
    year = parameters.get("publication_year")
    if type(year) is int and year > 0:
        return dict(
            year=year,
            source=parameters.get("publication_year_source") or "parameters.publication_year",
        )
    metadata = case / "publication.json"
    if not metadata.is_file():
        metadata = (case.parents[1] if case.parent.name == "regional-tea" else case) / "task.json"
    filename = ""
    if metadata.is_file() and not metadata.is_symlink():
        filename = json.loads(metadata.read_text(encoding="utf-8")).get("file") or ""
    match = re.search(r"_(\d{4})_正文\.(?:pdf|md)$", str(filename), re.I)
    filename_year = int(match[1]) if match else None
    years = set()
    for route in parameters["routes"]:
        text = route.get("conversion_basis", "")
        years.update(re.findall(r"((?:19|20)\d\d)年?(?:仅作为|为|是)?发表年", text))
        years.update(re.findall(r"发表年份?(?:为|是|：|:|=)\s*((?:19|20)\d\d)", text))
    if filename_year:
        if years and years != {str(filename_year)}:
            return dict(year=None, source="发表年证据冲突")
        return dict(year=filename_year, source="正文文件名")
    if len(years) == 1:
        return dict(year=int(years.pop()), source="conversion_basis 发表年说明")
    return dict(year=None, source=None)


def year_record(reported, pub, label, stop, *, assumed=False, source="reported"):
    proxy = assumed or reported is None or reported == 0
    effective = reported
    if proxy:
        effective = pub["year"] - 1 if pub["year"] else None
        source = "publication_year_minus_one"
    if effective is None:
        stop(f"{label}缺失，无法确认论文发表年份")
    elif type(effective) is not int or effective not in CPI:
        stop(f"{label}{'代理' if proxy else ''}年份 {effective} 超出支持范围 2005–2024")
        effective = None
    return dict(
        reported_year=reported,
        effective_year=effective,
        year_source=source,
        is_proxy=proxy,
        requires_review=proxy or effective is None,
    )


def normalize_years(route, entry, index, prov, pub, mode, stop, description=""):
    """基准快照用模型原口径核验，地区迁移单独使用有效年份。"""
    reported = route.get("cost_year")
    basis = route.get("conversion_basis", "")
    temporary = bool(re.search(r"仅作为发表年|暂用.{0,8}试算|发表年.{0,8}(?:代用|代理|占位)", basis))
    base = year_record(
        reported,
        pub,
        "成本基年",
        stop,
        assumed=temporary or route.get("cost_year_source") in ("assumption", "proxy"),
    )
    base["evidence"] = route.get("cost_year_source") or basis
    # 某些旧包只在项目说明中声明全厂共用发表年占位，逐设备的明确依据优先。
    borrowed = bool(re.search(r"发表年.{0,12}(?:报价年份代理|成本年代理|作为代理|暂用|试算年)", description))
    equipment = []
    for j, item in enumerate(entry["equipment"]):
        path = f"plants[{index}].equipment[{j}]"
        proof = prov.get(path + ".cost_year") or prov.get(f"plants[*].equipment[{j}].cost_year", {})
        price = prov.get(path + ".purchased_cost", {})
        assumed = (
            proof.get("type") == "assumption"
            or (
                not proof
                and base["is_proxy"]
                and borrowed
                and item.get("cost_year") == pub["year"]
                and not re.search(r"(?:调整|换算|更新)至", price.get("basis", ""))
            )
            or (not proof and temporary and item.get("cost_year") == reported)
            or (
                not proof
                and base["is_proxy"]
                and (mode == "screening" or "资本代理" in price.get("basis", ""))
            )
        )
        rec = year_record(
            item.get("cost_year"), pub, f"设备 {item['name']} 报价年", stop, assumed=assumed
        )
        rec.update(
            name=item["name"],
            target_year=item.get("target_year"),
            evidence=proof.get("basis") or ("项目说明标记为临时代理" if assumed else None),
        )
        equipment.append(rec)
        # 原生未给报价年时不调价。零占位与空值保持同义，避免用 0 查 CEPCI。
        if not item.get("cost_year"):
            item["cost_year"] = None
        if item.get("target_year", 2024) in (0, None):
            item["target_year"] = item.get("cost_year") or rec["effective_year"]
    operating = (
        year_record(2016, pub, "运营基年", stop, source="reviewed") if mode == "mixed_year" else base
    )
    scope = route.get("cost_year_scope")
    if mode != "mixed_year" and (
        scope == "capital"
        or (not scope and not base["is_proxy"] and MIXED_OPERATING_YEARS.search(basis))
    ):
        operating = year_record(None, pub, "运行价格基年", stop)
        operating["evidence"] = basis
    prices = {}
    keys = dict(route.get("price_years") or {})
    sources = {}
    for raw in route["inputs"]:
        if "price_year" in raw or "cost_year" in raw:
            keys[raw["key"]] = raw.get("price_year", raw.get("cost_year"))
            sources[raw["key"]] = raw.get("price_year_source")
    for key, value in keys.items():
        sources_text = sources.get(key) or ""
        assumed = sources_text in ("assumption", "proxy") or bool(
            re.search(r"暂用|发表年.{0,8}(?:代理|代用|占位)", str(sources_text))
        )
        prices[key] = year_record(value, pub, key + " 价格基年", stop, assumed=assumed)
        prices[key]["evidence"] = sources_text
    for field in ("variable_opex_inputs", "plant_products", "operator_hourly_rate"):
        entries = entry["plant"].get(field, {})
        if field == "operator_hourly_rate":
            entries = {field: entries}
        for key, data in entries.items():
            path = field if field == key else f"{field}.{key}"
            proof = prov.get(f"plants[{index}].plant.{path}.price_year", {})
            if key not in keys and ("price_year" in data or proof):
                prices[key] = year_record(
                    data.get("price_year", proof.get("value")),
                    pub,
                    key + " 价格基年",
                    stop,
                    assumed=proof.get("type") == "assumption",
                    source="provenance" if proof else "project",
                )
                prices[key]["evidence"] = proof.get("basis")
    return dict(base=base, operating=operating, equipment=equipment, prices=prices)


def year_noise(year, index, share=1.0):
    """±2 年均匀候选的对数标准差，按金额暴露占比一阶近似。"""
    series = CEPCI if index == "CEPCI" else CPI
    window = [y for y in range(year - 2, year + 3) if y in CPI and y in series]
    sigma = pstdev(math.log(series[year] / series[y]) for y in window)
    return dict(
        group="transfer",
        id=f"base-year/{year}",
        scope="paper",
        axis="T",
        sigma=sigma * share,
        index=index,
        years=window,
        share=share,
    )
