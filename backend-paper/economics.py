"""Check published cost evidence against the inputs and the calculation."""
from copy import deepcopy
import math
from pathlib import Path
import sys

# 独立 Paper CLI 从任务工作目录启动，PYTHONPATH 只包含 src 和 backend-paper。
ROOT = str(Path(__file__).resolve().parents[1])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from finacial_scenerio.unit_adapter import convert_input, daily_product_kg, operating_days, validate_units

METRICS = {
    "annual_output": "kg/year", "isbl": "currency", "fixed_capital": "currency",
    "total_capital": "currency", "variable_opex": "currency/year",
    "fixed_opex": "currency/year",
}
CATEGORIES = ("feedstock", "electricity", "steam", "water", "fuel", "catalyst",
              "solvent", "other_consumables", "waste", "labor", "maintenance", "overhead")
TOLERANCE = {key: (0.03 if key == "annual_output" else 0.10) for key in METRICS}


def number(value, *, positive=False):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0 or (positive and not value):
        raise ValueError("Expected a finite nonnegative number" + (" greater than zero" if positive else ""))
    return value


def source(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Provide a document page/table reference or a reason")


def validate_evidence(data):
    if data.get("publication_year") is not None and type(data["publication_year"]) is not int:
        raise ValueError("publication_year must be an integer or null")
    routes = data["routes"]
    if not isinstance(routes, list) or not routes:
        raise ValueError("Evidence needs at least one route")
    names = set()
    for route in routes:
        name = route["name"]
        source(name)
        source(route["boundary"])
        if name in names:
            raise ValueError(f"Duplicate evidence route {name}")
        names.add(name)
        for field in ("source_currency", "currency", "conversion_basis"):
            source(route[field])
        if route.get("cost_year") is not None and type(route["cost_year"]) is not int:
            raise ValueError(f"{name}: cost_year must be an integer")
        price_years = route.get("price_years") or {}
        if not isinstance(price_years, dict) or any(y is not None and type(y) is not int for y in price_years.values()):
            raise ValueError(f"{name}: price_years needs field names and integer years or null")
        if route["currency"] == route["source_currency"] and route["factor"] != 1:
            raise ValueError(f"{name}: same-currency nominal factors must be 1")
        number(route["factor"], positive=True)
        coverage = route["coverage"]
        if set(coverage) != set(CATEGORIES):
            raise ValueError(f"{name}: coverage must address {', '.join(CATEGORIES)}")
        for entry in coverage.values():
            if entry["status"] not in ("documented", "missing", "included_in_total", "not_applicable", "excluded"):
                raise ValueError(f"{name}: unrecognized coverage status")
            source(entry["basis"])
        keys = set()
        for item in route["inputs"]:
            key = item["key"]
            if item.get("price_year") is not None and type(item["price_year"]) is not int:
                raise ValueError(f"{key}: price_year must be an integer or null")
            source(key)
            dim = validate_units(item)
            if not key.endswith("_" + dim) or key in keys:
                raise ValueError(f"{name}: use unique input keys ending in _{dim}")
            keys.add(key)
            number(item["quantity"], positive=True)
            number(item["price"])
            source(item["quantity_source"])
            source(item["price_source"])
        seen = set()
        for point in route["references"]:
            metric = point["metric"]
            if metric in seen or metric not in METRICS or point["unit"] != METRICS[metric]:
                raise ValueError(f"{name}: duplicate or invalid reference {metric}")
            seen.add(metric)
            number(point["value"], positive=True)
            source(point["source"])
        for entry in route.get("excluded_capital", []):
            source(entry)
    return data


def normalized_input(line, plant, factor):
    # 只有单位产品物耗依赖主产品质量。按年或运行日记账也适用于非质量功能单位。
    daily = daily_product_kg(plant) if line["basis"] in ("t_product", "kg_product") else None
    target = line["key"].rsplit("_", 1)[-1] if "key" in line else validate_units(line)
    return convert_input(line, target, daily, operating_days(plant["plant_utilization"]), factor)


def expected_input(line, plant, factor):
    result = normalized_input(line, plant, factor)
    return result.consumption, result.price


def validate_conversions(evidence, project, proposals):
    """Validate optional legacy API proposals against local Pint values."""
    if not isinstance(proposals, dict) or set(proposals) != {"routes"}:
        raise ValueError("API conversion response must contain routes")
    expected_routes = {route["name"]: route for route in evidence["routes"]}
    plants = {route["name"]: route["plant"] for route in project["plants"]}
    proposed_routes = proposals["routes"]
    if not isinstance(proposed_routes, list) or len(proposed_routes) != len(expected_routes):
        raise ValueError("API conversion response has an incomplete route list")
    audited = {}
    seen_routes = set()
    for row in proposed_routes:
        if not isinstance(row, dict) or set(row) != {"name", "inputs"}:
            raise ValueError("API conversion route has an invalid shape")
        name = row["name"]
        if name not in expected_routes or name in seen_routes or name not in plants:
            raise ValueError("API conversion route does not match paper evidence")
        seen_routes.add(name)
        lines = {line["key"]: line for line in expected_routes[name]["inputs"]}
        inputs = row["inputs"]
        if not isinstance(inputs, list) or len(inputs) != len(lines):
            raise ValueError(f"{name}: API conversion response has an incomplete input list")
        daily = plants[name]
        converted = {}
        for item in inputs:
            if not isinstance(item, dict) or set(item) != {
                "key", "consumption", "price", "consumption_unit", "price_unit",
                "formula", "basis"
            }:
                raise ValueError(f"{name}: API conversion input has an invalid shape")
            key = item["key"]
            if key not in lines or key in converted:
                raise ValueError(f"{name}: API conversion input key is unexpected or repeated")
            target_unit = key.rsplit("_", 1)[-1]
            if item["consumption_unit"] != target_unit:
                raise ValueError(f"{name}/{key}: API returned the wrong consumption unit")
            if item["price_unit"] != f"{expected_routes[name]['currency']}/{target_unit}":
                raise ValueError(f"{name}/{key}: API returned the wrong price unit")
            formula, expected_price = expected_input(lines[key], daily, expected_routes[name]["factor"])
            consumption, price = item["consumption"], item["price"]
            if (type(consumption) not in (int, float) or not math.isfinite(consumption)
                    or consumption < 0 or type(price) not in (int, float)
                    or not math.isfinite(price) or price < 0):
                raise ValueError(f"{name}/{key}: API returned an invalid converted number")
            if not isinstance(item["formula"], str) or not item["formula"].strip():
                raise ValueError(f"{name}/{key}: API conversion formula is missing")
            if not isinstance(item["basis"], str) or not item["basis"].strip():
                raise ValueError(f"{name}/{key}: API conversion basis is missing")
            if not math.isclose(consumption, formula, rel_tol=1e-6, abs_tol=1e-9):
                raise ValueError(f"{name}/{key}: API quantity conversion failed deterministic validation")
            if not math.isclose(price, expected_price, rel_tol=1e-6, abs_tol=1e-9):
                raise ValueError(f"{name}/{key}: API price conversion failed deterministic validation")
            converted[key] = dict(consumption=consumption, price=price,
                                  consumption_unit=item["consumption_unit"],
                                  price_unit=item["price_unit"], formula=item["formula"],
                                  basis=item["basis"])
        audited[name] = converted
    if seen_routes != set(expected_routes):
        raise ValueError("API conversion response omitted an evidence route")
    return audited


def only_prices_changed(previous, current):
    """Return edited prices by (route, input) when all other project values match."""
    normalized = deepcopy(current)
    edits = {}
    for old, new in zip(previous["plants"], normalized["plants"]):
        for key, line in new["plant"]["variable_opex_inputs"].items():
            before = old["plant"]["variable_opex_inputs"].get(key)
            if before and line["price"] != before["price"]:
                edits[(new["name"], key)] = (before["price"], line["price"])
                line["price"] = before["price"]
    return edits if normalized == previous else {}


def apply_inputs(evidence, project, baseline=None, original=None, conversions=None):
    """Use local Pint values and preserve explicit price-only edits."""
    anchor = deepcopy(project)
    if baseline:
        # The model may omit the analysis/output generated by the backend.
        for key in ("analysis", "output"):
            if key in baseline:
                anchor[key] = baseline[key]
    # Compare against the unmodified paper baseline, including previously accepted prices.
    reference = original or baseline
    edits = only_prices_changed(reference, anchor) if reference else {}
    if conversions is not None:
        validate_conversions(evidence, project, conversions)
    audit_rows = []
    references = {route["name"]: route for route in evidence["routes"]}
    for route in project["plants"]:
        ref = references.get(route["name"])
        plant = route["plant"]
        if ref is None or plant.get("currency", "USD") != ref["currency"]:
            continue
        for line in ref["inputs"]:
            key = line["key"]
            result = normalized_input(line, plant, ref["factor"])
            unit = key.rsplit("_", 1)[-1]
            price = edits.get((route["name"], key), (None, result.price))[1]
            audit_rows.append(dict(
                route=route["name"], key=key, consumption=result.consumption, price=price,
                consumption_unit=unit, price_unit=ref["currency"] + "/" + unit,
                formula=result.formula, basis=line["basis"], provider="pint",
                source_daily=result.source_daily, source_unit=result.source_unit,
                converted_price=result.price, converted_daily_cost=result.daily_cost,
                price_override=price != result.price, validation="passed_deterministic_check",
            ))
            plant["variable_opex_inputs"][key] = dict(consumption=result.consumption, price=price)
    return audit_rows


def audit(evidence, project, trials, baseline=None):
    checks, issues = [], []
    plants = {route["name"]: route["plant"] for route in project["plants"]}
    trial_by_name = {trial["name"]: trial for trial in trials}
    references = {route["name"]: route for route in evidence["routes"]}
    edits = only_prices_changed(baseline, project) if baseline else {}
    if plants.keys() != references.keys():
        issues.append(dict(code="route_mismatch", expected=list(references), actual=list(plants)))
    for route in project["plants"]:
        for item in route["equipment"]:
            if "installation_factor" in item:
                issues.append(dict(code="unsupported_installation_factor", route=route["name"],
                                   equipment=item["name"]))
    for name in sorted(references.keys() & plants.keys()):
        route, plant = references[name], plants[name]
        trial = trial_by_name[name]
        if trial["currency"] != route["currency"]:
            issues.append(dict(code="currency_mismatch", route=name, expected=route["currency"], actual=trial["currency"]))
            continue
        for line in route["inputs"]:
            key = line["key"]
            quantity, price = expected_input(line, plant, route["factor"])
            # Compare against the original documented price for an explicit price-only scenario.
            price = edits.get((name, key), (price, price))[1]
            actual = plant["variable_opex_inputs"].get(key)
            for field, expected in (("consumption", quantity), ("price", price)):
                value = actual[field] if actual else None
                if value is None or not math.isclose(value, expected, rel_tol=1e-5, abs_tol=1e-9):
                    issues.append(dict(code="input_mismatch", route=name, key=key, field=field, expected=expected,
                                       actual=value, source=line["quantity_source" if field == "consumption" else "price_source"]))
        for point in route["references"]:
            metric = point["metric"]
            if metric == "annual_output" and trial.get("annual_output_unit", "kg/year") != point["unit"]:
                issues.append(dict(code="annual_output_unit_mismatch", route=name,
                                   expected=point["unit"], actual=trial["annual_output_unit"],
                                   source=point["source"]))
                continue
            expected = point["value"] * (1 if metric == "annual_output" else route["factor"])
            if metric == "variable_opex" and edits:
                expected += sum(plant["variable_opex_inputs"][key]["consumption"] * 365
                                * plant["plant_utilization"] * (new - old)
                                for (edited_route, key), (old, new) in edits.items() if edited_route == name)
            actual = trial["economics"].get(metric)
            if actual is None:
                issues.append(dict(code="missing_engine_metric", route=name, metric=metric,
                                   expected=expected, source=point["source"]))
                continue
            error = (actual - expected) / expected if expected else None
            state = "pass" if math.isclose(actual, expected, rel_tol=0, abs_tol=1e-8) or (error is not None and abs(error) <= TOLERANCE[metric]) else "deviation"
            row = dict(route=name, metric=metric, expected=expected, actual=actual, relative_error=error,
                       tolerance=TOLERANCE[metric], source=point["source"], status=state)
            checks.append(row)
            if state == "deviation":
                issues.append(dict(code="reference_deviation", **row))
    gaps = [dict(route=r["name"], category=category, **entry) for r in evidence["routes"]
            for category, entry in r["coverage"].items() if entry["status"] == "missing"]
    metrics = {(row["route"], row["metric"]) for row in checks}
    has_cost_reference = any(metric != "annual_output" for _, metric in metrics)
    status = "needs_review" if issues or gaps else "matched_reported_metrics" if has_cost_reference else "calculated"
    return dict(status=status, checks=checks, issues=issues, coverage_gaps=gaps, price_scenario=bool(edits))
