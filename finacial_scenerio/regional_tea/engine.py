"""Regional prices, paired draws and native pre-tax discounted cash flow."""
from copy import deepcopy
from itertools import combinations
import math
import hashlib
import numpy as np
from paper_uq import GSD
from proxy import planner, tariffs
from scenario_uq import migration
from scenario_uq.openpytea_runner import plant, evaluate
from scenario_uq.sampling import Draws, EXPERIMENTS, summary
from .normalization import CEPCI, units_per_tonne, year_noise
from .profile import BANDS, CPI, FX


def catalog(db, year):
    # Reuse the same annual quote set for all regions and routes.
    db.eu_power = {}
    jobs, _ = planner.plan(
        db,
        year,
        tariffs.choose_power,
        tariffs.SUBREGIONS,
        tariffs.BANDS,
    )
    return {j["id"]: j for j in jobs}


def settings(db, job, route, year):
    opts = deepcopy(job["settings"])
    reg = job["id"]
    target = route["band"]
    for v in route["items"]:
        item = v["commodity"]
        if item == "CO2":
            item = opts["commodities"]["co2_kg"]
        opts["commodities"][v["key"]] = item
    if not route["power_mwh"] or reg.startswith("CN-") or target == "IG":
        return opts
    # The IG donor and fit in the reference catalog are invalid for other loads.
    opts["proxies"].pop("electricity", None)
    if year not in db.eu_power:
        db.eu_power[year] = {
            r: {p.details["variant"]: p for p in db.get_scenario(r, year, "electricity")}
            for r, in db.db.execute("SELECT region_id FROM regions WHERE region_id LIKE 'EU-%'")
        }
    quotes = db.eu_power[year]
    opts.update(power_region=reg, tariff=target)
    if target in quotes[reg]:
        return opts
    for band in sorted(
        BANDS,
        key=lambda b: abs(BANDS.index(target) - BANDS.index(b)),
    ):
        if band not in quotes[reg]:
            continue
        try:
            fit = planner.band_fit(quotes, band, target)
        except ValueError:
            continue
        opts["tariff"] = band
        opts["proxies"]["electricity"] = dict(
            method="band",
            source=reg,
            source_ids=[quotes[reg][band].price_id],
            factor=fit["factor"],
            reason=f"当地 {band} 按同年配对价格比修正至 {target}",
            scores={
                "S": min(
                    5,
                    2 + abs(BANDS.index(target) - BANDS.index(band)),
                )
            },
            axis="S",
            calibration={k: v for k, v in fit.items() if k != "errors"},
        )
        return opts
    pool = {r: q[target] for r, q in quotes.items() if target in q}
    proxy = planner.cross(
        "electricity",
        reg,
        year,
        pool,
        planner.pool_fit(pool),
        dict(method="median", years=[year], G=5, S=1),
    )
    opts["proxies"]["electricity"] = proxy
    opts["power_region"] = proxy["source"]
    return opts


def exchange(route, base):
    if route["currency"] == "USD":
        return 1
    if route.get("mode") == "annual" and base == route["year"]:
        return 1 / 0.951
    return FX[route["currency"], base]


def factors(route, year, *, capital_year=None, operating_year=None):
    base = capital_year or route["year"]
    op = operating_year or route.get("operating_year", base)
    if base not in CPI or op not in CPI or year not in CPI:
        raise ValueError(f"成本基年或目标年无有效指数（资本 {base}，运营 {op}，目标 {year}）")
    fx, op_fx = exchange(route, base), exchange(route, op)
    return dict(
        cepci=fx * CEPCI[year] / CEPCI[base] / route.get("source_location", 1),
        cpi=op_fx * CPI[year] / CPI[op],
        operating_year=op,
        operating_fx=op_fx,
        location=1,
        usd_per_source=fx,
        base=base,
        year=year,
    )


def localize_fixed(entry, route, year):
    """设备报价只做换汇，CEPCI 留给原生引擎。绝对金额单独迁移一次。"""
    p = entry["plant"]
    info = route["year_info"]
    linked = migration.LINKED | {
        "interest_working_capital",
        "rent_of_land_costs",
        "environmental_charges",
        "operating_supplies",
    }
    if route.get("linked_overhead"):
        linked.add("general_plant_overhead")
    audit = []
    for eq, rec in zip(entry["equipment"], info["equipment"], strict=True):
        base = rec["effective_year"]
        fx = exchange(route, base)
        eq["purchased_cost"] *= fx
        eq.update(cost_year=base, target_year=year)
        audit.append(
            dict(rec, usd_per_source=fx, cepci_ratio=CEPCI[year] / CEPCI[base], scenario_year=year)
        )

    amounts = []

    def migrate(obj, key, capital, name=None):
        if obj.get(key) is None:
            return
        name = name or key
        rec = info["prices"].get(name, info["base" if capital else "operating"])
        base = rec["effective_year"]
        f = factors(route, year, capital_year=base, operating_year=base)
        factor = f["cepci" if capital else "cpi"]
        obj[key] *= factor
        amounts.append(dict(rec, key=name, capital=capital, factor=factor))

    for key in p.get("fixed_capital_components", {}):
        migrate(p["fixed_capital_components"], key, True)
    migrate(p, "working_capital", True)
    migrate(p["operator_hourly_rate"], "rate", False, "operator_hourly_rate")
    for key in p.get("fixed_opex_components", {}):
        migrate(p["fixed_opex_components"], key, key in linked)
    return audit, amounts


def fixed_costs(entry, equipment, amounts):
    """利用引擎自身的费用响应分解资本联动、变动费加成及独立金额。

    OpenPyTEA 对投资和各项单价呈线性响应。用相同配置的增量计算保留
    绝对覆盖、默认比例及 fp 的实际语义，不复制引擎的系数和分母。
    """
    local = plant(entry)
    local.calculate_levelized_cost()
    fc, op = float(local.fixed_capital), float(local.fixed_production_costs)
    if not (fc > 0 and op > 0):
        raise ValueError("地区固定资本或固定运营费用无效")
    cap_keys = {a["key"] for a in amounts if a["capital"]}
    proxy_keys = {a["key"] for a in amounts if a["is_proxy"]}

    def doubled(keys, indexes):
        test = deepcopy(entry)
        p = test["plant"]
        for i in indexes:
            test["equipment"][i]["purchased_cost"] *= 2
        for field in ("fixed_capital_components", "fixed_opex_components"):
            for key, value in p.get(field, {}).items():
                if key in keys and value is not None:
                    p[field][key] *= 2
        if "working_capital" in keys:
            p["working_capital"] *= 2
        if "operator_hourly_rate" in keys:
            p["operator_hourly_rate"]["rate"] *= 2
        obj = plant(test)
        obj.calculate_fixed_opex()
        return float(obj.fixed_capital) - fc, float(obj.fixed_production_costs) - op

    _, linked = doubled(cap_keys, range(len(equipment)))
    test = deepcopy(local)
    for v in test.variable_opex_inputs.values():
        v["price"] = 0
    variable_fee = op - float(test.calculate_fixed_opex())
    if abs(variable_fee) < 1e-10 * op:
        variable_fee = 0
    weights = {}
    if variable_fee:
        rate = variable_fee / local.variable_production_costs
        weights = {
            k: rate * v["consumption"] * local.plant_utilization * 365
            for k, v in local.variable_opex_inputs.items()
        }
    constant = op - linked - variable_fee
    if abs(constant) < 1e-10 * op:
        linked += constant
        constant = 0
    proxy_equipment = [i for i, v in enumerate(equipment) if v["is_proxy"]]
    capital_proxy = operating_proxy = linked_proxy = 0
    if proxy_equipment or proxy_keys & cap_keys:
        delta_fc, delta_linked = doubled(proxy_keys & cap_keys, proxy_equipment)
        capital_proxy = delta_fc / fc
        linked_proxy = delta_linked / linked if linked else 0
    if constant and proxy_keys - cap_keys:
        operating_proxy = doubled(proxy_keys - cap_keys, [])[1] / constant
    return dict(
        fixed_capital=fc,
        fixed_opex=op,
        linked=linked,
        constant=constant,
        variable_weights=weights,
        capital_proxy=capital_proxy,
        operating_proxy=operating_proxy,
        linked_proxy=linked_proxy,
    )


def localize(db, entry, route, job, year, legacy):
    opts = settings(db, job, route, year)
    region = job["id"]
    entry = deepcopy(entry)
    p = entry["plant"]
    p.update(currency="USD", loc_factor=1, region=region, country=opts["country"])
    equipment, amounts = localize_fixed(entry, route, year)
    proxy_year = next((v["effective_year"] for v in [*equipment, *amounts] if v["is_proxy"]), None)
    p["plant_products"][route["product"]]["price"] = 0
    if route.get("mode") == "mixed_year":
        p["plant_products"]["CO2_allowance_kg"]["price"] = 0
    records = []
    for item in route["items"]:
        key = item["key"]
        paper = dict(
            item,
            log_components={a: math.log(GSD[a][n - 1]) for a, n in item["scores"].items()},
        )
        if item.get("unit_conversion_proxy"):
            paper["unit_conversion_proxy"] = item["unit_conversion_proxy"]
        if not legacy:
            paper["shared_id"] = (
                key + "/" + hashlib.sha256(item["source"].encode()).hexdigest()[:12]
            )
        annual_ref = item.get("reference_eur_kg")
        if annual_ref:
            paper.update(target_unit="kg", shared_id=key)
        additional = item["kind"] == "additional_capex"
        rec = item["year_info"]
        base = rec["effective_year"]
        if additional:
            paper["key"] = "fixed_capital"
        f = factors(
            route,
            year,
            capital_year=base if additional else None,
            operating_year=base if not additional and key != "fixed_capital" else None,
        )
        locked = item.get("price_mode") == "fixed"
        if locked:
            fx = exchange(route, year)
            row = dict(key=key, route=route["id"], paper_id=item["id"], original=item["value"],
                       value=item["value"] * fx, kind="C", source=item["source"], price_mode="fixed",
                       statistic="mean", linked=0, parts=[], scores={}, fixed_fx=fx,
                       reason=f"用户固定价 · {year} 年换汇系数 {fx:g}，不使用地区报价或价格指数")
        else:
            row = migration.resolve(db, paper, region, year, opts, f)
        row["year_info"] = rec
        row["index_factors"] = f
        if key == "fixed_capital":
            # 汇总项排在所有地区单价与追加资本之后，按本地项目实际金额取值。
            fixed = fixed_costs(entry, equipment, amounts)
            row.update(value=fixed[key], equipment=equipment, overrides=amounts)
            if fixed["capital_proxy"] > 0:
                row["parts"].append(year_noise(proxy_year, "CEPCI", fixed["capital_proxy"]))
        elif key == "fixed_opex":
            row.update(
                value=fixed[key],
                linked=fixed["linked"],
                constant=fixed["constant"],
                variable_weights=fixed["variable_weights"],
                dynamic_markup=bool(fixed["variable_weights"]),
                reason="按地区资本和变动费用重算，保留逐项绝对金额覆盖与原生比例加成。",
            )
            # 绝对维修费等可能与设备使用不同的基年。替换联动项的年份暴露，
            # 其余资本扰动仍配对，避免在资本扰动之上再乘一次代理年份。
            if fixed["linked"] and not math.isclose(
                fixed["linked_proxy"], fixed["capital_proxy"], abs_tol=1e-10
            ):
                row["linked_year_parts"] = (
                    [year_noise(proxy_year, "CEPCI", fixed["linked_proxy"])]
                    if fixed["linked_proxy"] > 0
                    else []
                )
            if not fixed["constant"]:
                row["parts"] = [v for v in row["parts"] if v["group"] == "paper"]
                row["scores"] = {}
            if fixed["operating_proxy"] > 0:
                row["parts"].append(year_noise(proxy_year, "CPI", fixed["operating_proxy"]))
        elif not locked and "audit" not in row and rec["is_proxy"] and row["value"]:
            row["parts"].append(year_noise(base, "CEPCI" if additional else "CPI"))
        if item.get("commodity") == "electricity" and "audit" not in row:
            raise ValueError(f"{route['id']} · {key} 未取得目标地区情景电价或电力代理，拒绝回退论文电价")
        if additional:
            row.update(key=key, period=item["period"], reason="追加资本按投资指数调整，在原发生期计入一次")
            p["additional_capex_cost"][key.split("/", 1)[1]] = row["value"]
        if not locked and row["value"] == 0 and row["kind"] == "C":
            row.update(parts=[], reason="有依据的零价，未匹配到地区报价，固定为零")
        if row.get("commodity") in {"hydrogen", "methanol", "ethylene_oxide"} and not annual_ref:
            scores = {"S": 4, "B": 4}
            row.update(kind="B", scores=scores, reason="同名库价，规格、供应方式与交付边界待核实")
            for axis, sigma in migration.residual(scores, row["audit"]["components"]).items():
                if sigma:
                    row["parts"].append(
                        dict(
                            group="transfer",
                            id=row["commodity"] + "/" + axis,
                            axis=axis,
                            sigma=sigma,
                        )
                    )
            ref = item["value"] * f["cpi"]
            if ref and not 0.2 <= row["value"] / ref <= 5:
                row["warning"] = "当地报价与论文迁移价相差超过 5 倍，保留原报价，需核验规格及贸易量"
                row["reason"] += "。" + row["warning"]
        if annual_ref and "audit" in row:
            converted = row["value"]
            row["value"] = item["value"] * converted / annual_ref
            row["annual_ratio"] = dict(
                paper_eur_kg=annual_ref, target_usd_kg=converted, original_eur_year=item["value"]
            )
            row["kind"] = "B"
            row["reason"] = "按年费与报价比估算，" + (
                row["reason"] if row["commodity"] != "hydrogen" else "氢气供应规格待核实"
            )
            # Keep annual expenditure evidence uncertainty even after replacing a quote.
            row["parts"].append(
                dict(
                    group="paper",
                    id="annual/" + item["id"],
                    axis="C",
                    sigma=paper["log_components"]["C"],
                )
            )
            if row["commodity"] == "hydrogen":
                for axis, sigma in migration.residual(
                    {"S": 4, "B": 4}, row["audit"]["components"]
                ).items():
                    row["parts"].append(
                        dict(group="transfer", id="hydrogen/" + axis, axis=axis, sigma=sigma)
                    )
        proxy = row.get("proxy", {})
        row["match"] = {"A": "A1", "B": "A2", "C": "C"}[row["kind"]]
        if locked:
            row["match"] = "固定价"
        if row.get("audit", {}).get("conversion_proxy"):
            row["match"] = "A2"
            row["reason"] = "当地报价经 API 工程单位代理换算。" + row.get("reason", "")
        if proxy.get("method") in ("donor", "median") or (
            item["commodity"] == "electricity" and region in tariffs.SUBREGIONS
        ):
            row["match"] = "B1"
        row.update(
            category=item["kind"],
            unit=item["unit"].replace(route["currency"], "USD", 1),
            paper_matrix=item["matrix"],
            paper_scores=item["scores"],
        )
        if item["kind"] == "credit":
            p["plant_products"][key]["price"] = row["value"]
        elif key in p["variable_opex_inputs"]:
            p["variable_opex_inputs"][key]["price"] = row["value"]
        records.append(row)
    return entry, records


def cashflow(entry, rows, draws):
    """Run the native cash flow in chunks, including ramp schedules and side revenue."""
    obj = plant(entry)
    p = entry["plant"]
    ref = {r["key"]: r["value"] for r in rows}
    dynamic = any(v.get("dynamic_markup") and "variable_weights" not in v for v in rows)
    y = np.empty(len(draws["fixed_capital"]))
    for i in range(0, len(y), 1000):
        sl = slice(i, i + 1000)
        model = deepcopy(obj)
        fc = draws["fixed_capital"][sl] / ref["fixed_capital"]
        model.update_configuration(
            dict(
                project_lifetime=np.full(fc.size, p["project_lifetime"]),
                interest_rate=np.full(fc.size, p["interest_rate"]),
            )
        )
        for key in p["variable_opex_inputs"]:
            model.variable_opex_inputs[key]["price"] = draws[key][sl]
        for key in p["plant_products"]:
            if key in draws:
                model.plant_products[key]["price"] = draws[key][sl]
        model.fixed_capital_components = {
            k: v * fc for k, v in p.get("fixed_capital_components", {}).items() if v is not None
        }
        if p.get("working_capital") is not None:
            model.working_capital = p["working_capital"] * fc
        model.calculate_fixed_capital(fc=fc * p.get("fc", 1.0))
        # The engine already recalculates some maintenance from sampled ISBL.
        # Normalize to the sampled aggregate, never add those charges twice.
        current = model.calculate_fixed_opex(fp=1.0)
        if dynamic:
            draws["fixed_opex"][sl] *= current / ref["fixed_opex"]
        model.calculate_fixed_opex(fp=draws["fixed_opex"][sl] / current)
        model.calculate_cash_flow()
        # Native one-off amounts are scalar. Substitute only their sampled
        # differences in the corresponding discounted capital columns.
        for name, amount in (p.get("additional_capex_cost") or {}).items():
            col = p["additional_capex_years"][name] - 1
            model.capital_cost_array[:, col] += draws["additional_capex/" + name][sl] - amount
        y[sl] = units_per_tonne(next(iter(p["plant_products"]))) * model._levelized_cost()
        np.testing.assert_allclose(
            model.fixed_capital,
            draws["fixed_capital"][sl],
            rtol=1e-10,
        )
        np.testing.assert_allclose(
            model.fixed_production_costs,
            draws["fixed_opex"][sl],
            rtol=1e-10,
        )
    if not np.isfinite(y).all():
        raise ValueError("LCOP 非有限值")
    return y


def compare(values):
    if len(values) < 2:
        return {}
    arr = np.stack(list(values.values()))
    winners = arr == arr.min(axis=0)
    shares = (winners / winners.sum(axis=0)).mean(axis=1)
    pairs = []
    for a, b in combinations(values, 2):
        diff = values[b] - values[a]
        pairs.append(
            dict(
                a=a,
                b=b,
                lower=float(np.mean(diff > 0)),
                tie=float(np.mean(diff == 0)),
                difference=summary(diff),
            )
        )
    return dict(cheapest=dict(zip(values, shares)), pairs=pairs)


def simulate(db, project, profile, job, year, n, seed):
    localized = any(it["commodity"] for route in profile["routes"] for it in route["items"])
    gen = Draws(job["id"] if localized else "paper_only", year, n, seed)
    routes = []
    values = {}
    arrays = {}
    local = deepcopy(project)
    local["project"] = dict(
        name=profile["paper"] + " " + job["name"] + " " + str(year),
        description="USD，主产品售价置零，仅用于税前 LCOP。",
    )
    for i, route in enumerate(profile["routes"]):
        rid = route["id"]
        entry, rows = localize(
            db,
            project["plants"][i],
            route,
            job,
            year,
            profile["legacy"],
        )
        local["plants"][i] = entry
        scalar = plant(entry)
        mult = units_per_tonne(route["product"])
        baseline = mult * scalar.calculate_levelized_cost()
        cap, op, side, prod = scalar._discounted_totals()
        costs = {
            k: float((v * mult / prod)[0])
            for k, v in dict(capital=cap, operation=op, credit=-side).items()
        }
        stats = {}
        error = 0.0
        for exp, groups in EXPERIMENTS.items():
            draws = gen.sample(rows, groups)
            y = cashflow(entry, rows, draws)
            if profile["legacy"]:
                reference, err = evaluate(entry, rows, draws)
                np.testing.assert_allclose(y, reference, rtol=1e-10)
                error = max(error, err)
            if exp == "E0":
                np.testing.assert_allclose(y, baseline, rtol=1e-10)
                error = max(error, float(np.max(abs(y - baseline))))
            if exp == "E4":
                values[rid] = y
                for row in rows:
                    x = draws[row["key"]]
                    row["sample"] = summary(x)
                    row["correlation"] = (
                        float(np.corrcoef(y, x)[0, 1]) if np.ptp(x) and np.ptp(y) else None
                    )
            stats[exp] = summary(y)
            arrays[exp + "__" + rid] = y
        routes.append(
            dict(
                id=rid,
                stats=stats,
                costs=costs,
                mapping=rows,
                error=error,
            )
        )
    return (
        dict(
            id=job["id"],
            name=job["name"],
            routes=routes,
            **(compare(values) if profile.get("comparable", True) else {}),
        ),
        local,
        arrays,
    )
