"""共享物理单位白名单。论文文本不会作为 Pint 表达式执行。"""
from functools import lru_cache

from pint import UnitRegistry

U = UnitRegistry()
# 标况体积不等于现场体积。未给温压、气体种类时不允许直接跨维度换算。
U.define("normal_cubic_meter = [normal_volume]")
_UNITS = {
    "kg": U.kg,
    "t": U.metric_ton,
    "g": U.g,
    "short_ton": U.short_ton,
    "kWh": U.kWh,
    "MWh": U.MWh,
    "MJ": U.MJ,
    "GJ": U.GJ,
    "kWhth": U.kWh,
    "MWhth": U.MWh,
    "L": U.liter,
    "m3": U.meter**3,
    "Nm3": U.normal_cubic_meter,
}
_ALIASES = {
    "tonne": "t",
    "tonnes": "t",
    "metric ton": "t",
    "metric tonne": "t",
    "metric_ton": "t",
    "公吨": "t",
    "吨": "t",
    "short ton": "short_ton",
    "千克": "kg",
    "公斤": "kg",
    "千瓦时": "kWh",
    "兆瓦时": "MWh",
    "kWh_e": "kWh",
    "MWh_e": "MWh",
    "kWh_th": "kWhth",
    "MWh_th": "MWhth",
    "m³": "m3",
    "m^3": "m3",
    "Nm³": "Nm3",
    "Nm^3": "Nm3",
    "升": "L",
}
# 模型优先使用基本单位。热量保留标签以免套入工业电价。
_BASES = {"mass": "kg", "energy": "kWh", "volume": "m3", "normal_volume": "Nm3"}
MODEL_UNITS = frozenset(_UNITS)


def canonical(token):
    if not isinstance(token, str):
        raise ValueError("物理单位必须是字符串")
    token = token.strip()
    if token.lower() in {"ton", "tons"}:
        raise ValueError("ton 含义不明确，请注明公吨 t 或美制短吨 short_ton")
    token = _ALIASES.get(token, token)
    if token not in _UNITS:
        raise ValueError(f"不支持的物理单位 {token}")
    return token


def unit(token):
    return _UNITS[canonical(token)]


def compatible(source, target):
    try:
        return unit(source).is_compatible_with(unit(target))
    except ValueError:
        return False


@lru_cache(maxsize=256)
def scale(source, target):
    """数量乘以该倍率，单价除以该倍率。"""
    if not compatible(source, target):
        raise ValueError(f"单位不兼容 {source} → {target}")
    return float(U.Quantity(1, unit(source)).to(unit(target)).magnitude)


def model_unit(token):
    if canonical(token) in {"kWhth", "MWhth"}:
        return "kWhth"
    return next(base for base in _BASES.values() if compatible(token, base))


def product_unit(product):
    suffix = product.rsplit("_", 1)[-1]
    if suffix not in {"kg", "t"} or "_" not in product:
        raise ValueError("主产品计量单位需确认，仅支持 _kg 或 _t")
    return suffix


def units_per_tonne(product):
    return scale("t", product_unit(product))


# 兼容原有经济库的 UNITS 接口。倍率均由同一注册表推导。
UNITS = {
    name: (dim, scale(name, base))
    for name in (*_UNITS, *_ALIASES)
    for dim, base in _BASES.items()
    if compatible(name, base)
}
