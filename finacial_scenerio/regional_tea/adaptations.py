"""Evidence-bound exceptions for exploratory studies. A changed package needs a fresh review."""
import json
import hashlib
from pathlib import Path

REVIEWS = json.loads(Path(__file__).with_name("reviews.json").read_text())
NOTES = {
    "mixed_year": [
        "资本按 2017 年、运行费用与售氧按 2016 年迁移。氧价由总收入反推，地区情景不计未经核实的碳权收入。",
        "沿用 5,072 万 EUR 固定资本及 483 万 EUR 营运资金。排除上游捕集及电解装置投资，CO₂ 采购和 R245fa 补充是否包含在差额中未知。",
    ],
    "screening": [
        "原论文统一成本年缺失。按代理年迁移筛选资本和工艺水，移除英国 1.02 区位系数。",
        "仅估算已建模费用。R03 缺甲烷费用及购电，R04–R07 仅含最低电解电耗。人工等缺口及未定价副产品均未补入，禁止路线排名与胜率解读。",
    ],
    "annual": [
        "氢气、CO₂ 按表 6 年费乘目标单价与表 3 报价之比估算。缺价时按购买力迁移，不将年费认定为实测物耗。",
        "公用工程和未分配费用保留总额。缺少独立流量、燃料和溶剂明细，同一报价来源可能产生相同地区结果。",
    ],
}


def fingerprint(data, validation):
    # Ignore presentation metadata. Keep actual routes, inputs, boundaries and all evidence.
    content = {**data, "project": {"plants": data["project"]["plants"]}}
    return hashlib.sha256(json.dumps([content, validation], sort_keys=True).encode()).hexdigest()


def identify(data, validation):
    key = fingerprint(data, validation)
    return REVIEWS.get(key)


def apply_priors(mode, items):
    for v in items:
        k = v["key"]
        if mode == "annual" and k in ("H2_cost_year", "CO2_cost_year"):
            v.update(
                commodity="hydrogen" if k == "H2_cost_year" else "CO2",
                reference_eur_kg=5.30 if k == "H2_cost_year" else 0.05307,
            )
        if mode == "screening" and v["kind"].startswith("fixed"):
            v.update(
                matrix="PM-07", scores=dict(R=5, C=5, S=4, B=5), reason="整厂资本及费用因子为筛选估算，存在大额缺项。"
            )
        if mode == "mixed_year" and k == "oxygen_kg":
            v.update(
                matrix="PM-06", scores=dict(R=4, C=4, S=3, B=4), reason="总收入扣除甲醇和碳权收入后反推，实际可售率未知。"
            )
        if mode == "annual" and v["kind"] == "annual":
            v.update(
                matrix="PM-05", scores=dict(R=2, C=3, S=3, B=3), reason="表 6 列示年度金额，物耗和计价细节未独立核验。"
            )
