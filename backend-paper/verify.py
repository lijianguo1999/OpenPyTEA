"""Validate a native OpenPyTEA project and execute exactly what will be downloaded."""
import json
from copy import deepcopy
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from openpytea.io import run_openpytea, _safe_filename

from economics import audit, apply_inputs, daily_product_kg, operating_days

ANALYSES = ("fixed_capital", "fixed_opex", "variable_opex", "levelized_cost")


def dumps(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2)


def unique_keys(items):
    obj = {}
    for key, value in items:
        if key in obj:
            raise ValueError(f"Duplicate JSON key: {key}")
        obj[key] = value
    return obj


def decode(raw):
    if raw.startswith("```") and raw.endswith("```"):
        raw = raw.split("\n", 1)[-1][:-3]
    try:
        result = json.loads(raw, object_pairs_hook=unique_keys)
    except json.JSONDecodeError as exc:
        # A response can close the envelope one brace early before provenance.
        # Repair that delimiter only, then reparse with duplicate-key detection.
        before = raw[:exc.pos].rstrip()
        tail = raw[exc.pos:]
        if exc.msg == "Extra data" and before.endswith("}") and tail.startswith(',"provenance":'):
            result = json.loads(before[:-1] + tail, object_pairs_hook=unique_keys)
        elif exc.msg == "Extra data" and tail.strip() and set(tail.strip()) == {"}"}:
            # Some CLI turns append a redundant envelope closer after a valid object.
            result = json.loads(before, object_pairs_hook=unique_keys)
            if not isinstance(result, dict) or not {"project", "report", "provenance"}.issubset(result):
                raise
        else:
            raise
    dumps(result)  # refuse NaN / Infinity even in optional fields
    if not isinstance(result, dict):
        raise ValueError("Expected a JSON object.")
    return result


def positive_number(value, label, allow_zero=False):
    if type(value) not in (float, int) or not math.isfinite(value) or value < 0 or (not allow_zero and not value):
        raise ValueError(f"{label} must be a finite {'nonnegative' if allow_zero else 'positive'} number.")


def check_route(route, index):
    name = route["name"]
    p = route["plant"]
    if not isinstance(name, str) or not name.strip() or name != p["plant_name"] or _safe_filename(name) in {".", ".."}:
        raise ValueError(f"plants[{index}] needs matching nonempty name and plant_name.")
    for field in ("country", "region", "process_type"):
        if not isinstance(p[field], str) or not p[field].strip():
            raise ValueError(f"{name} needs {field}.")
    for field in ("interest_rate", "tax_rate", "plant_utilization"):
        positive_number(p[field], f"{name}.{field}", field != "plant_utilization")
        if p[field] > 1:
            raise ValueError(f"{name}.{field} must be a fraction.")
    if type(p["project_lifetime"]) is not int or not 2 <= p["project_lifetime"] <= 150:
        raise ValueError(f"{name}.project_lifetime must be an integer in [2,150].")
    positive_number(p["operator_hourly_rate"]["rate"], "operator rate", True)
    if type(p["operators_hired"]) is not int or p["operators_hired"] < 0:
        raise ValueError("operators_hired must be a nonnegative integer.")
    if not isinstance(route["equipment"], list) or not route["equipment"]:
        raise ValueError(f"{name} needs equipment or a documented capital estimate.")
    for equipment in route["equipment"]:
        if "purchased_cost" in equipment:
            positive_number(equipment["purchased_cost"], "purchased_cost")
    for group, key in (("plant_products", "production"), ("variable_opex_inputs", "consumption")):
        if not isinstance(p[group], dict) or not p[group]:
            raise ValueError(f"{name} needs {group}.")
        for stream, values in p[group].items():
            positive_number(values[key], f"{name}.{stream}.{key}")
            positive_number(values["price"], f"{name}.{stream}.price", True)


def verify(project, evidence=None, baseline=None):
    meta, routes = project["project"], project["plants"]
    if not isinstance(meta["name"], str) or not meta["name"].strip() or not isinstance(meta["description"], str):
        raise ValueError("Provide project name and description.")
    if not isinstance(routes, list) or not 1 <= len(routes) <= 50:
        raise ValueError("Provide between 1 and 50 complete routes.")
    names = set()
    for i, route in enumerate(routes):
        check_route(route, i)
        names.add(_safe_filename(route["name"]).casefold())
    if len(names) != len(routes):
        raise ValueError("Give each route a distinct name and output folder.")
    active = project.get("active_plant", 0)
    if type(active) is not int or not 0 <= active < len(routes):
        raise ValueError("Invalid active_plant index.")
    # Only execute the bounded base-case analyses. Never accept model-provided paths or workloads.
    project = dict(project={"name": meta["name"], "description": meta["description"]},
                   active_plant=active, plants=routes,
                   analysis={"additional_capex": any(p["plant"].get("additional_capex_cost") for p in routes),
                             "direct_costs": {"run": False}, "cash_flow": {"run": False},
                             "sensitivity": {"run": False, "cases": [], "plants": []},
                             "monte_carlo": {"run": False, "plants": []},
                             "tornado": {"run": False, "plants": []},
                             **{key: {"run": True} for key in ANALYSES}},
                   output=dict(save_json=True, save_plots=False, plot_format="png", dpi=300))
    with TemporaryDirectory(prefix="openpytea-check-") as work:
        config = Path(work) / "project.json"
        config.write_text(dumps(project), encoding="utf-8")
        output = Path(work) / "results"
        results = run_openpytea(config, output)["plants"]
        totals = {
            route["name"]: json.loads((output / _safe_filename(route["name"])
                                        / f"{_safe_filename(route['name'])}_plant_results.json").read_text())
            for route in routes
        }
    trials = []
    for route in routes:
        name = route["name"]
        runs = results[name]
        if not all(runs.get(a) for a in ANALYSES):
            raise ValueError(f"{name} did not return all required results.")
        components = runs["levelized_cost"]["components"][0]
        positive_number(components["CAPEX"], f"{name} capital cost")
        positive_number(components["OPEX"], f"{name} operating cost")
        lcop = max(0.0, sum(components.values()))
        plant = route["plant"]
        detail = totals[name]
        capital = detail["capital_costs"]
        product = next(iter(plant["plant_products"]))
        mass_product = product.endswith(("_kg", "_t"))
        daily = daily_product_kg(plant) if mass_product else plant["plant_products"][product]["production"]
        economics = dict(
            annual_output=daily * operating_days(plant["plant_utilization"]),
            isbl=capital["isbl"], fixed_capital=capital["fixed_capital"],
            total_capital=capital["fixed_capital"] + (capital["working_capital"] or 0),
            variable_opex=detail["variable_opex"]["total"], fixed_opex=detail["fixed_opex"]["total"],
        )
        trials.append(dict(name=name, annual_output_unit="kg/year" if mass_product else "native/year", lcop=lcop, components=components, economics=economics,
                           product=product,
                           currency=route["plant"].get("currency", "USD")))
    dumps(trials)
    validation = {"structure": True, "calculated": True, "gaps": [], "base_trials": trials}
    if evidence is not None:
        validation["economics"] = audit(evidence, project, trials, baseline)
        validation["gaps"] = [
            f"{row['route']} · {row['category']}: {row['basis']}"
            for row in validation["economics"]["coverage_gaps"]
        ]
    return project, validation


def version(data, mode, title, evidence=None, baseline=None, original=None, conversions=None):
    provenance = data["provenance"]
    if not isinstance(provenance, list) or not provenance or not isinstance(data["report"], str) or not data["report"].strip():
        raise ValueError("Provide provenance and report.")
    for item in provenance:
        if not isinstance(item["path"], str) or item["type"] not in ("reported", "derived", "assumption", "user"):
            raise ValueError("Each provenance record needs a path and valid type.")
        for key in ("basis", "quote", "url"):
            if item.get(key) is not None and not isinstance(item[key], str):
                raise ValueError(f"Expected text in provenance.{key}")
    if type(data["estimated"]) is not bool:
        raise ValueError("estimated must be boolean.")
    estimated = data["estimated"] or any(item["type"] == "assumption" for item in provenance)
    if mode == "strict" and estimated:
        raise ValueError("Strict mode forbids estimates. Request missing information from the user.")
    project = deepcopy(data["project"])
    conversion_audit = []
    if evidence is not None:
        conversion_audit = apply_inputs(evidence, project, baseline, original, conversions)
    project, validation = verify(project, evidence, original or baseline)
    if validation.get("economics"):
        provider = "pint" if conversion_audit else "not_required"
        validation["economics"]["conversion_api"] = dict(provider=provider, status="completed", usage=None)
        if conversion_audit:
            validation["economics"]["conversion_audit"] = conversion_audit
    return dict(id=uuid4().hex, title=title, project=project, estimated=estimated, validation=validation,
                provenance=provenance, report=data["report"], economic_evidence=evidence,
                economic_baseline=(original or baseline)
                if validation.get("economics", {}).get("price_scenario") else None)
