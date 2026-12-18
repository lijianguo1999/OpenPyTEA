"""Economic semantics independent of paper folder, route order and product names."""
import math
import re
from finacial_scenerio.unit_adapter import MODEL_UNITS as UNITS
from . import DB
from economic_uq import EconomicDatabase

ALIASES = {
    "co2_kg": "CO2",
    "captured_co2_kg": "CO2",
    "carbon_dioxide_kg": "CO2",
    "h2_kg": "hydrogen",
    "activated_charcoal_norit_kg": "activated_carbon",
    "electricity_kwh": "electricity",
    "wind_electricity_kwh": "electricity",
    "净购电_mwh": "electricity",
    "购电_mwh": "electricity",
    "天然气_mwh": "natural_gas",
    "electrolysis_electricity_kwh": "electricity",
    "electrolysis_kwh": "electricity",
    "capture_power_kwh": "electricity",
}
THERMAL_CUES = re.compile(r"steam|heating|heat|thermal|蒸汽|供热|热量|热能", re.I)
ELECTRICITY_CUES = re.compile(
    r"electricity|electrical|electrolysis|grid.?power|purchased.?power|net.?power|"
    r"electric.?power|购电|用电|电耗|电力|电能|电解用电",
    re.I,
)


def electricity_intent(key, basis=""):
    """True only when the parameter label itself identifies an electric input."""
    label = str(key)
    if THERMAL_CUES.search(label):
        return False
    return bool(ELECTRICITY_CUES.search(label))


def commodities():
    with EconomicDatabase(DB) as db:
        return {r[0] for r in db.db.execute("SELECT commodity_id FROM commodities")}


def commodity_catalog():
    with EconomicDatabase(DB) as db:
        return [
            dict(id=row[0], name=row[1], units=sorted((row[2] or "").split(",")) if row[2] else [])
            for row in db.db.execute(
                "SELECT c.commodity_id,c.name,group_concat(DISTINCT p.unit) "
                "FROM commodities c LEFT JOIN prices p USING(commodity_id) "
                "GROUP BY c.commodity_id,c.name ORDER BY c.commodity_id"
            )
        ]


def provenance_index(records):
    table = {}
    for row in records:
        path = row["path"].removeprefix("project.")
        if path in table:
            raise ValueError("系谱路径重复 " + path)
        table[path] = row
    return table


def evidence(index, path, item, stop, source_values=None, source_daily=None):
    """Resolve exact values, subfields, group and wildcard records without promoting prose to numbers."""
    refs = []
    numeric = set()

    def matches_evidence(field, value, rec):
        if not source_values:
            return False
        candidates = [source_values.get(field)]
        if field == "consumption":
            candidates.append(source_values.get("quantity"))
            # 推导系谱可保留原单位的日量。只接受已通过独立量价核对的确定性换算。
            if (
                source_daily is not None
                and rec.get("type") == "derived"
                and not math.isclose(value, item[field], rel_tol=1e-8)
                and math.isclose(value, source_daily, rel_tol=1e-8)
            ):
                conversions.append(
                    dict(
                        path=rec["path"],
                        value=value,
                        unit=source_values["quantity_unit"],
                        daily_model=item[field],
                    )
                )
                return True
        return any(
            isinstance(x, (int, float)) and math.isclose(value, x, rel_tol=1e-8) for x in candidates
        )

    conversions = []
    parent, key = path.rsplit(".", 1)
    for field in ["", *item.keys()]:
        full = path + ("." + field if field else "")
        for name in dict.fromkeys((full, re.sub(r"plants\[\d+\]", "plants[*]", full))):
            if name not in index:
                continue
            rec = index[name]
            refs.append(rec)
            value = rec.get("value")
            if not field and isinstance(value, dict):
                for k in value.keys() & item.keys():
                    if isinstance(value[k], (float, int)):
                        numeric.add(k)
                        # Provenance may retain a source-basis value while the engine
                        # stores a converted value. Accept that only when the value
                        # agrees with the corresponding structured source evidence.
                        matches_source = matches_evidence(k, value[k], rec)
                        if not matches_source and not math.isclose(value[k], item[k], rel_tol=1e-8):
                            stop(name + "." + k + " 系谱与项目矛盾")
            elif isinstance(value, (int, float)):
                matches = [
                    k
                    for k in item
                    if k in ("consumption", "production", "price")
                    and math.isclose(item[k], value, rel_tol=1e-8)
                ]
                if not field and len(matches) > 1:
                    continue
                k = field or (matches[0] if matches else "price")
                numeric.add(k)
                matches_source = matches_evidence(k, value, rec)
                if not matches_source and not math.isclose(value, item[k], rel_tol=1e-8):
                    stop(name + " 系谱与项目矛盾")
    for name in dict.fromkeys((parent, re.sub(r"plants\[\d+\]", "plants[*]", parent))):
        if name in index:
            rec = index[name]
            refs.append(rec)
            vals = rec.get("value")
            if isinstance(vals, dict) and isinstance(vals.get(key), dict):
                for k in item.keys() & vals[key].keys():
                    if isinstance(vals[key][k], (float, int)):
                        numeric.add(k)
                        matches_source = matches_evidence(k, vals[key][k], rec)
                        if not matches_source and not math.isclose(
                            vals[key][k], item[k], rel_tol=1e-8
                        ):
                            stop(name + "." + key + " 系谱与项目矛盾")
    text = " ".join(dict.fromkeys(str(v.get("basis") or v.get("quote") or "") for v in refs))
    status = (
        "numeric"
        if "price" in numeric
        else "partial"
        if numeric
        else "text"
        if text
        else "project_only"
    )
    result = dict(
        paths=[v["path"] for v in refs], status=status, basis=text, numeric=sorted(numeric)
    )
    if conversions:
        result["source_daily_conversions"] = conversions
    return result


def classify(key, field, v, currency, proof, catalog, stop):
    k = key.lower()
    unit = key.rsplit("_", 1)[-1]
    commodity = None
    if field == "plant_products":
        if unit not in UNITS or re.search("allowance|policy|subsidy|credit", k):
            stop(key + " 政策抵扣或非实物副产品需核查")
        return "credit", unit, None, "sale_price"
    if k.endswith("_cost_year"):
        return ("residual" if "unallocated" in k else "annual"), "year", None, "annual_amount"
    if "unallocated" in k and k.endswith("_" + currency.lower() + "_per_day") and v["price"] == 1:
        return "residual", "运行日", None, "daily_amount"
    if k.endswith("_" + currency.lower()) and v["price"] == 1:
        labor = "labor" in k or "labour" in k
        return ("amount" if labor else "residual"), "原币金额", None, ("labor" if labor else "balance")
    if k.endswith("_operating_day") and v["consumption"] == 1:
        return "residual", "运行日", None, "daily_amount"
    if "_per_kg_" in k:
        return "amount", "kg主产品", None, "specific_cost"
    if unit not in UNITS:
        stop(key + " 费用维度未知")
    if unit in ("kWhth", "MWhth"):
        return "input", unit, None, "thermal_energy"
    commodity = ALIASES.get(k)
    if not commodity and unit == "kg" and k[:-3] in catalog:
        commodity = k[:-3]
    if (
        unit == "kWh"
        and k.startswith("natural_gas_")
        and re.search(r"MWth|MW热|天然气|USD/GJ|EUR/GJ", proof["basis"], re.I)
    ):
        return "input", unit, None, "fuel_energy"
    if unit in {"kWh", "kWhth", "MWh", "MJ", "GJ"} and not commodity:
        if THERMAL_CUES.search(key) or THERMAL_CUES.search(proof.get("basis", "")):
            return "input", unit, None, "thermal_energy"
        if unit == "kWh" and electricity_intent(key, proof.get("basis", "")):
            return "input", unit, None, "electricity_candidate"
        if unit == "kWh":
            return "input", unit, None, "unmapped_energy"
    if commodity == "CO2" and re.search(r"capture cost|捕集成本", proof["basis"], re.I):
        return "input", unit, None, "capture_service"
    return (
        "input",
        unit,
        commodity,
        ("dedicated_power" if unit == "kWh" and not commodity else "physical_input"),
    )


def tier(routes, comp, gaps, mode, legacy, errors):
    if errors:
        return "blocked", False
    complete = all(
        {"annual_output", "variable_opex", "fixed_opex"} <= set(r["verified"])
        and set(r["verified"]) & {"total_capital", "fixed_capital"}
        for r in routes
    )
    if mode == "screening" or any(r["weak_evidence"] for r in routes):
        grade = "C"
    elif (
        mode
        or legacy
        or gaps
        or any(r.get("has_year_proxy") for r in routes)
        or not complete
        or comp["status"] != "matched_reported_metrics"
    ):
        grade = "B"
    else:
        grade = "A"
    same = (
        len({(r["product"].removesuffix("_kg").removesuffix("_t"), r["boundary"]) for r in routes})
        == 1
    )
    return grade, grade != "C" and (same or bool(legacy) or mode == "annual")


def economic_profile(profile):
    parameters = []
    for route in profile["routes"]:
        for v in route["items"]:
            unit = v["target_unit"]
            quantity = v.get("quantity")
            parameters.append(
                dict(
                    parameter_id=v["id"],
                    route=route["id"],
                    field=v["key"],
                    commodity_id=v["commodity"],
                    category=v["kind"],
                    economic_type=v.get("economic_type", v["kind"]),
                    quantity=quantity,
                    quantity_unit=unit + "/运行日" if quantity is not None else None,
                    annual_quantity=v.get("annual_quantity"),
                    price=v["value"],
                    price_unit=v["unit"],
                    cost_year=v["year_info"]["effective_year"],
                    year_info=v["year_info"],
                    reported_year=v["year_info"]["reported_year"],
                    source=v["source"],
                    commodity_mapping=v.get("mapping_advice"),
                    unit_conversion_proxy=v.get("unit_conversion_proxy"),
                    evidence=v.get("evidence"),
                    migration_method=v["migration_method"],
                    uq_matrix=v["matrix"],
                    scores=v["scores"],
                    reason=v["reason"],
                    review_required=v["year_info"]["requires_review"]
                    or profile["grade"] != "A"
                    or v.get("evidence", {}).get("status") != "numeric",
                )
            )
    return dict(
        paper=profile["paper"],
        publication=profile["publication"],
        years={r["id"]: r["year_info"] for r in profile["routes"]},
        grade=profile["grade"],
        ready=profile["ready"],
        comparable=profile["comparable"],
        notes=profile["notes"],
        gaps=profile["gaps"],
        errors=profile["errors"],
        parameters=parameters,
    )
