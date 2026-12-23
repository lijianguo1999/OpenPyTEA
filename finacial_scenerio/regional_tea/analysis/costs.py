"""Discounted gross-cost accounting for a saved localized plant."""
from math import isclose
import numpy as np
from ..engine import plant, units_per_tonne


def reconcile(a, b, what):
    if not isclose(a, b, abs_tol=1e-6, rel_tol=1e-9):
        raise ValueError(f"{what} 无法核对 {a} / {b}")


def breakdown(entry, route, row):
    model = plant(entry)
    mult = units_per_tonne(route["product"])
    total = float(model.calculate_levelized_cost()) * mult
    reconcile(total, row["stats"]["E0"]["mean"], "E0")
    cap, _, _, output = model._discounted_totals()
    ramps, fixed, var = model.resolved_cost_ramps
    discount = mult / float(output[0]) / (1 + model.interest_rate) ** np.arange(1, len(var) + 1)
    capital = float(model.fixed_capital * (ramps @ discount[: len(ramps)]))
    costs = {
        "fixed_capital": capital,
        "fixed_opex": float(model.fixed_production_costs * (fixed @ discount)),
    }
    for key, value in (entry["plant"].get("additional_capex_cost") or {}).items():
        period = entry["plant"]["additional_capex_years"][key]
        costs["additional_capex/" + key] = float(discount[period - 1] * value)
    working = float(mult * cap[0] / output[0]) - sum(
        v for k, v in costs.items() if k != "fixed_opex"
    )
    if abs(working) > 1e-8:
        costs["working_capital"] = working
    scale = float(var @ discount) * 365 * model.plant_utilization
    weights = {k: v["consumption"] * scale for k, v in model.variable_opex_inputs.items()}
    weights.update(
        {
            k: -mult * v["production"] / model.plant_products[model.main_product]["production"]
            for k, v in model.plant_products.items()
            if k != model.main_product and v["price"]
        }
    )
    mapping = {m["key"]: m for m in row["mapping"]}
    for k, w in weights.items():
        costs[k] = float(w * mapping[k]["value"])
    if total == 0 and sum(costs.values()) < 0:
        costs["lcop_floor"] = -sum(costs.values())
    reconcile(sum(costs.values()), total, "分项")
    amounts = dict(local=0.0, spec=0.0, donor=0.0, paper=0.0, unassigned=0.0)
    for key, value in costs.items():
        if key == "lcop_floor":
            continue
        m = mapping["fixed_capital" if key == "working_capital" else key]
        group = {"A1": "local", "A2": "spec", "B1": "donor", "C": "paper"}.get(
            m["match"], "unassigned"
        )
        if m["match"] == "固定价":
            group = "fixed_price"
            amounts.setdefault(group, 0.0)
        amounts[group] += max(value, 0)
    gross = sum(amounts.values())
    coverage = {k: v / gross for k, v in amounts.items()} if gross else {}
    if gross:
        reconcile(sum(coverage.values()), 1, "覆盖率")
    return costs, coverage, weights


def waterfall(route, cost, weights, params):
    if not route.get("reported_year") or route.get("year_info", {}).get("base", {}).get("is_proxy"):
        return dict(reason="原文统一基年不明确，无法确定可比基准。")
    f = route["factors"]
    fx = f["usd_per_source"]
    original = route["base"] * fx
    items = {v["key"]: v for v in route["items"]}
    # Capital, including the net working-capital draw, scales with the same factor.
    cap = sum(
        v
        for k, v in cost.items()
        if k == "working_capital" or k == "fixed_capital" or k.startswith("additional_capex/")
    )
    before = cap * fx / f["cepci"]
    indexed = cap * route["source_location"]
    changes = {"投资指数": indexed - before, "区位调整": cap - indexed}
    annual = next(m["value"] for m in params if m["key"] == "fixed_opex")
    if not annual and items["fixed_opex"]["value"]:
        return dict(reason="目标固定费用为零，无法从年费还原原文分项。")
    fixed = cost["fixed_opex"] - items["fixed_opex"]["value"] * fx * (
        cost["fixed_opex"] / annual if annual else 0
    )
    changes["固定费用"] = fixed
    by_key = {m["key"]: m for m in params}
    price = 0
    for k, w in weights.items():
        item = items[k]
        ref = item["value"] * w
        if item["kind"] == "credit":
            changes["副产收入"] = changes.get("副产收入", 0) + cost[k] - ref * fx
        else:
            factor = by_key[k].get("fixed_fx", by_key[k].get("index_factors", f)["cpi"])
            changes["运行指数与汇率"] = changes.get("运行指数与汇率", 0) + ref * (factor - fx)
            price += cost[k] - ref * factor
    changes["地区换价"] = price
    if "lcop_floor" in cost:
        changes["成本零下限"] = cost["lcop_floor"]
    residual = sum(cost.values()) - original - sum(changes.values())
    if abs(residual) > 1e-6:
        if route.get("mode") != "mixed_year":
            return dict(reason="原始成本边界与分项未能核对，暂不展示瀑布图。")
        changes["取消碳权收入及边界差额"] = residual
    reconcile(original + sum(changes.values()), sum(cost.values()), "瀑布图")
    return dict(base=original, changes=changes)
