"""Resolve a single price source per input and preserve explicit D01 cost overrides."""
import csv
from copy import deepcopy
import hashlib
import math
from pathlib import Path

import yaml
from economic_uq import OpenPyTEAAdapter
from economic_uq.openpytea_adapter import select_quotes
from finacial_scenerio.unit_adapter import compatible
from paper_uq import ROOT, ROUTES, UNITS, GSD

CONFIG = Path(__file__).parent / "config"
LINKED = {"maintenance_costs", "taxes_insurance_costs"}


def config(name):
    return yaml.safe_load((CONFIG / (name + ".yaml")).read_text())


def factor_table(year):
    rules = config("migration_rules")
    with (ROOT / "src/openpytea/data/cepci_values.csv").open() as f:
        index = {int(r["year"]): float(r["cepci"]) for r in csv.DictReader(f)}
    base = rules["base_year"]
    return dict(
        cepci=index[year] / index[base],
        cpi=rules["cpi"][year] / rules["cpi"][base],
        location=rules["location_factor"],
    )


def update_fixed(entry, year, f):
    p = entry["plant"]
    capital = f["cepci"] * f["location"]
    other = f["cpi"] * f["location"]
    for equipment in entry["equipment"]:
        if equipment["cost_year"] != config("migration_rules")["base_year"]:
            raise ValueError("Unexpected equipment base year")
        equipment["target_year"] = year
    p["loc_factor"] = f["location"]
    for k in p["fixed_capital_components"]:
        p["fixed_capital_components"][k] *= capital
    p["operator_hourly_rate"]["rate"] *= other
    for k in p["fixed_opex_components"]:
        p["fixed_opex_components"][k] *= capital if k in LINKED else other


def residual(scores, components):
    result = {}
    for axis, score in scores.items():
        if type(score) != int or not 1 <= score <= 5:
            raise ValueError("Invalid proxy or migration score")
        # A calibrated combined residual (e.g. CGS) already covers its axes.
        if any(axis in c["component"] and len(c["component"]) > 1 for c in components):
            continue
        prior = sum(c["log_sigma"] ** 2 for c in components if c["component"] == axis)
        result[axis] = math.sqrt(
            max(
                0,
                math.log(GSD[axis][score - 1]) ** 2 - prior,
            )
        )
    return result


def resolve(db, paper, region, year, settings, f, linked=0):
    key = paper["key"]
    spec = config("parameter_mapping").get(key, {})
    item = settings.get("commodities", {}).get(key, spec.get(region, spec.get("default")))
    donor = settings.get("power_region", region) if item == "electricity" else region
    proxy = settings.get("proxies", {}).get(item)
    if proxy:
        donor = proxy.get("source", region)
    variant = settings["tariff"] if item == "electricity" else None
    candidates = db.get_scenario(donor, year, item, variant) if item else []
    target_unit = paper.get("target_unit") or UNITS.get(key)
    conversion_proxy = paper.get("unit_conversion_proxy")
    candidates = select_quotes(candidates, target_unit, conversion_proxy)
    if len(candidates) > 1 or (
        variant and not candidates and db.get_scenario(donor, year, item)
    ):
        raise ValueError("Ambiguous or invalid tariff/price " + str(item))
    if not candidates and paper.get("value") is None:
        return dict(
            kind="D",
            key=key,
            route=paper["route"],
            reason="缺少基准价格",
        )
    rec = dict(
        key=key,
        route=paper["route"],
        unit=paper["unit"],
        original=paper["value"],
        paper_id=paper["id"],
        statistic="mean",
        parts=[],
        linked=0,
    )
    parts = rec["parts"]
    if candidates:
        price = candidates[0]
        fx = {"CNY": 1 / settings["cny_per_usd"]} if price.currency == "CNY" else {}
        used_conversion_proxy = bool(
            conversion_proxy
            and price.unit == conversion_proxy.get("source_unit")
            and conversion_proxy.get("target_unit") == target_unit
            and not compatible(price.unit, target_unit)
        )
        conf, audit = OpenPyTEAAdapter(db).convert(
            price,
            currency="USD",
            unit=price.unit if used_conversion_proxy else target_unit,
            fx=fx,
        )
        if used_conversion_proxy:
            factor = float(conversion_proxy["factor"])
            if not math.isfinite(factor) or not 1e-6 <= factor <= 1e6:
                raise ValueError("单位代理换算系数无效")
            relative = float(conversion_proxy["relative_uncertainty"])
            if not 0 <= relative <= 1:
                raise ValueError("单位代理相对不确定性无效")
            proxy_sigma = math.sqrt(math.log1p(relative**2))
            conf["price"] /= factor
            uncertainty = conf["price_uncertainty"]
            if uncertainty.get("dist_id") == 2:
                uncertainty["loc"] -= math.log(factor)
                uncertainty["std"] = math.hypot(uncertainty["std"], proxy_sigma)
                tail = db.config["distribution_rules"]["log_tail_sigma"]
                uncertainty["max"] = math.exp(uncertainty["loc"] + tail * uncertainty["std"])
            audit.update(
                unit_factor=1 / factor,
                source_unit=price.currency + "/" + price.unit,
                target_unit="USD/" + target_unit,
                conversion_proxy=dict(conversion_proxy),
                conversion_method="API-provided physical-property proxy",
            )
        rule = config("proxy_rules").get(item)
        if item == "electricity":
            rule = settings.get("power_proxy")
            if donor != region and not (rule or proxy):
                raise ValueError("Missing power transfer rule")
        if proxy:
            if price.price_id not in proxy["source_ids"] or price.details["year"] != year:
                raise ValueError("Proxy source mismatch")
            rule = deepcopy(rule or {"scores": {}, "reason": ""})
            for a, v in proxy["scores"].items():
                rule["scores"][a] = max(rule["scores"].get(a, 1), v)
            rule["reason"] = (proxy["reason"] + "。" + rule["reason"]).rstrip("。")
            conf["price"] *= proxy["factor"]
            rec["proxy"] = proxy
        rec.update(
            kind="B" if rule else "A",
            value=conf["price"],
            statistic=price.uncertainty["baseline_statistic"],
            audit=audit,
            variant=price.details["variant"],
            cell=price.details["cell"],
            sheet=price.details["sheet"],
            unknown=price.details["unknown"],
            db_reason=price.details["reason"],
            db_scores={k: price.details[k] for k in "RCTGSB"},
            commodity=item,
            source=price.details["workbook"],
            reason=rule["reason"] if rule else "按工业电价档位匹配",
        )
        for c in price.components:
            parts.append(
                dict(
                    group="db",
                    id=c["shared_factor_id"],
                    axis=c["component"],
                    sigma=c["log_sigma"],
                    **({"scope": donor} if proxy and donor != region else {}),
                )
            )
        if used_conversion_proxy and proxy_sigma:
            source = conversion_proxy["source"]
            digest = hashlib.sha256(f"{factor!r}/{source}".encode()).hexdigest()
            parts.append(
                dict(
                    group="transfer",
                    kind="conversion_proxy",
                    scope="paper",
                    id=f"unit-conversion/{item}/{price.unit}-{target_unit}/{digest}",
                    axis="S",
                    sigma=proxy_sigma,
                    source=source,
                )
            )
        if not math.isclose(
            math.hypot(*(x["sigma"] for x in parts)),
            conf["price_uncertainty"]["std"],
        ):
            raise ValueError("Database variance mismatch")
        if rule:
            rec["scores"] = rule["scores"]
            for axis, s in residual(rule["scores"], price.components).items():
                if s > 0:
                    parts.append(
                        dict(
                            group="transfer",
                            id=f"proxy/{item}/{axis}",
                            axis=axis,
                            sigma=s,
                        )
                    )
        if proxy:
            # 地区价格拟合包含报价噪声，未包含从原报价单位到论文单位的物性误差。
            sigma = proxy["calibration"]["rmse_log"]
            existing = sum(p["sigma"] ** 2 for p in parts if p.get("kind") != "conversion_proxy")
            extra = math.sqrt(max(0, sigma**2 - existing))
            if extra:
                parts.append(
                    dict(
                        group="transfer",
                        id=f"prediction/{item}/{region}",
                        axis=proxy["axis"],
                        sigma=extra,
                    )
                )
            # Split the annual estimator uncertainty out of the existing transfer budget.
            shared = proxy["calibration"].get("estimator_se", 0.0)
            if shared:
                axis = proxy["axis"]
                terms = [
                    p for p in parts
                    if p["group"] == "transfer" and p["axis"] == axis
                    and p.get("kind") != "conversion_proxy"
                ]
                budget = math.hypot(*(p["sigma"] for p in terms))
                if budget:
                    common = min(shared, budget)
                    for p in terms:
                        p["sigma"] *= math.sqrt(max(0, 1 - (common / budget) ** 2))
                    pool = price.details["variant"] if axis == "S" else region[:2]
                    parts.append(
                        dict(
                            group="transfer",
                            id=f"fit/{item}/{pool}",
                            scope="annual",
                            axis=axis,
                            sigma=common,
                        )
                    )
    elif item == "electricity":
        raise ValueError("No industrial tariff. D01 future wind assumption excluded.")
    else:
        category = key if key in ("fixed_opex", "fixed_capital") else "material"
        rule = config("migration_rules")["rules"][category]
        if proxy:
            if proxy["method"] != "paper":
                raise ValueError("Missing selected proxy")
            rec["proxy"] = proxy
            rule = deepcopy(rule)
            rule["scores"].update(proxy["scores"])
        val = (linked * f["cepci"] + (paper["value"] - linked) * f["cpi"]) * f["location"]
        if category == "fixed_capital":
            val = paper["value"] * f["cepci"] * f["location"]
        rec.update(
            kind="C",
            value=val,
            linked=linked * f["cepci"] * f["location"],
            reason=rule["reason"],
            scores=rule["scores"],
            source=paper["source"],
            factors=f,
        )
        source = paper["id"] if category != "material" else paper.get("shared_id", key)
        for axis, s in paper["log_components"].items():
            if s:
                parts.append(
                    dict(
                        group="paper",
                        id=f"paper/{source}/{axis}",
                        axis=axis,
                        sigma=s,
                    )
                )
        for axis, s in residual(rule["scores"], []).items():
            parts.append(
                dict(
                    group="transfer",
                    id=f"migration/{key}/{axis}",
                    axis=axis,
                    sigma=s,
                )
            )
    return rec


def localize(db, project, papers, region, year, settings):
    project = deepcopy(project)
    project["project"].update(
        name=f"D01 {region} {year}",
        description="USD，部分地区化。原厂址标签不参与换算，详见 mapping.json。",
    )
    f = factor_table(year)
    result = []
    for route, entry in zip(ROUTES, project["plants"], strict=True):
        p = entry["plant"]
        p.update(country=settings["country"], region=region)
        linked = sum(p["fixed_opex_components"][k] for k in LINKED)
        inputs = p["variable_opex_inputs"]
        for paper in papers:
            if paper["route"] != route:
                continue
            key = paper["key"]
            rec = resolve(
                db,
                paper,
                region,
                year,
                settings,
                f,
                linked if key == "fixed_opex" else 0,
            )
            if rec["kind"] == "D":
                raise ValueError("Review missing price " + key)
            if key in inputs:
                inputs[key]["price"] = rec["value"]
                inputs[key].pop("price_uncertainty", None)
            result.append(rec)
        update_fixed(entry, year, f)
    return project, result
