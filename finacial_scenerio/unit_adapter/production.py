"""从结构化原文量价计算每运行日投入。运行时间和利用率由模型给定。"""
import math
from dataclasses import dataclass

from .registry import U, canonical, compatible, model_unit, product_unit, scale, unit

_POWER = {"kW": "kWh", "MW": "MWh", "kWth": "kWhth", "MWth": "MWhth"}
_TIME = {"h": U.hour, "s": U.second}
_DENOMINATORS = {
    "operating_day": {"day", "d", "运行日"},
    "year": {"year", "yr", "a", "年"},
    "kg_product": {"kg", "kg_product"},
    "t_product": {"t", "tonne", "t_product"},
}


def _positive(value, label):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{label} 必须为有限正数")
    return value


def daily_product_kg(plant):
    product, data = next(iter(plant["plant_products"].items()))
    return _positive(data["production"], "日产量") * scale(product_unit(product), "kg")


def operating_days(utilization):
    if _positive(utilization, "利用率") > 1:
        raise ValueError("利用率不能超过 1")
    return 365 * utilization


def quantity_spec(line):
    """复合单位分母必须与 basis 一致，不能把每吨或每小时重复计入。"""
    basis = line["basis"]
    raw = line["quantity_unit"]
    if not isinstance(raw, str):
        raise ValueError("数量单位必须是字符串")
    numerator, sep, denominator = raw.strip().partition("/")
    numerator, denominator = numerator.strip(), denominator.strip()
    if basis == "rate":
        hours = _positive(line.get("hours_per_operating_day"), "每运行日小时数 hours_per_operating_day")
        if hours > 24:
            raise ValueError("每运行日小时数不能超过 24")
        if not sep and numerator in _POWER:
            numerator, denominator = _POWER[numerator], "h"
        if denominator not in _TIME:
            raise ValueError("rate 需要功率或带 /h、/s 的流量单位")
    elif basis not in _DENOMINATORS or (sep and denominator not in _DENOMINATORS[basis]):
        raise ValueError(f"数量单位 {raw} 与生产基准 {basis} 不一致")
    elif line.get("hours_per_operating_day") is not None:
        raise ValueError("仅 rate 基准允许指定每运行日小时数")
    return canonical(numerator), denominator


def _input_spec(line):
    source, denominator = quantity_spec(line)
    price = canonical(line["price_unit"])
    if not compatible(source, price):
        raise ValueError(f"数量与价格分母单位不兼容 {source} 和 {price}")
    target = model_unit(source)
    if model_unit(price) == "kWhth":
        if source not in ("MJ", "GJ") and target != "kWhth":
            raise ValueError("热量报价需明确热力投入，不能视为电价")
        target = "kWhth"
    if target == "kWhth" and line["price_unit"].strip() in {"kWh_e", "MWh_e"}:
        raise ValueError("热力投入不能套用电价")
    return source, denominator, target


def validate_units(line):
    return _input_spec(line)[2]


@dataclass(frozen=True)
class Converted:
    consumption: float
    price: float
    source_daily: float
    source_unit: str
    daily_cost: float
    formula: str


def convert_input(line, target, daily_kg, days, factor=1):
    """Pint 负责量纲、复合单位和单价分母。factor 只处理同一价格基年的币种。"""
    source, denom, expected = _input_spec(line)
    if not compatible(source, target) or (expected == "kWhth") != (model_unit(target) == "kWhth"):
        raise ValueError(f"单位不兼容 {source} → {target}")
    raw = _positive(line["quantity"], "投入量")
    price = line["price"]
    if type(price) not in (int, float) or not math.isfinite(price) or price < 0:
        raise ValueError("价格必须为有限非负数")
    factor = _positive(factor, "汇率")
    basis = line["basis"]
    amount = U.Quantity(raw, unit(source))
    if basis == "rate":
        hours = line["hours_per_operating_day"]
        amount = amount / _TIME[denom] * (hours * U.hour)
        operation = f" × {hours:.12g} h/运行日"
    elif basis == "year":
        amount /= _positive(days, "年运行天数")
        operation = f" ÷ {days:.12g} 运行日/年"
    elif basis in ("kg_product", "t_product"):
        per = unit("kg" if basis == "kg_product" else "t")
        production = U.Quantity(_positive(daily_kg, "日产量"), U.kg).to(per)
        amount = amount / per * production
        operation = f" × {production.magnitude:.12g} {basis.split('_')[0]}产品/运行日"
    else:
        operation = ""
    consumption = float(amount.to(unit(target)).magnitude)
    price_unit = line["price_unit"]
    price_scale = scale(price_unit, target)
    converted_price = price * factor / price_scale
    # 独立地按原文报价单位计算日费，防止同向放大数量与单价。
    daily_cost = float(amount.to(unit(price_unit)).magnitude) * price * factor
    if not all(
        math.isfinite(x) for x in (consumption, converted_price, daily_cost)
    ) or not math.isclose(daily_cost, consumption * converted_price, rel_tol=1e-10, abs_tol=1e-12):
        raise ValueError("换算前后运行日总费用不一致或非有限")
    formula = (
        f"[{basis}] {raw:.12g} {line['quantity_unit']}{operation} → {consumption:.12g} {target}/运行日，"
        f"{price:.12g}/{price_unit} × {factor:.12g} ÷ {price_scale:.12g} → {converted_price:.12g}/{target}，"
        f"日费 {daily_cost:.12g}"
    )
    return Converted(
        consumption,
        converted_price,
        float(amount.to(unit(source)).magnitude),
        source,
        daily_cost,
        formula,
    )
