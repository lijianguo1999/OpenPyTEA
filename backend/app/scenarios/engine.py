"""Deterministic partial localization. All currency amounts remain in the base plant currency."""
from copy import deepcopy
from pathlib import Path
import tempfile
import json
import csv
import io
import zipfile

from openpytea.io import run_openpytea
from app.extraction.protocol import dump, TEMPLATE
from .catalog import band, number
from .charts import svg

ALIASES = {
    "electricity": (
        "electricity",
        "electricity_conversion",
        "electricity_separation",
        "conversion_electricity",
        "separation_electricity",
        "power",
        "电力",
    ),
    "CO2": ("CO₂_feed", "carbon_dioxide_feed", "CO2_feed", "CO2", "二氧化碳"),
    "活性炭": ("solid_carbon_feed", "activated_carbon", "活性炭"),
}


def commodity(name):
    return next((key for key, names in ALIASES.items() if name in names), name)


def preferred_cn_tariff(candidates):
    """Choose the documented commercial two-part 110 kV benchmark when requested."""
    def rank(row):
        consumer = str(row.get("consumer", ""))
        tariff = str(row.get("tariff", ""))
        voltage = str(row.get("voltage", ""))
        quality = str(row.get("quality", ""))
        basis = str(row.get("basis", ""))
        return (
            int("工商业" in consumer or "工商业" in str(row.get("specification", ""))),
            int("两部制" in tariff),
            int("110" in voltage),
            int("全年覆盖" in quality),
            int("完整" in quality),
            int("加权" in basis),
            -int("缺月" in quality),
        )

    return max(candidates, key=rank) if candidates else None


def quote_price(quote, target_unit, currency, fx):
    code, sep, denom = quote["unit"].partition("/")
    if not sep:
        raise ValueError("Missing denominator")
    scale = {
        "kg": ("mass", 1),
        "t": ("mass", 1000),
        "g": ("mass", 0.001),
        "kWh": ("energy", 1),
        "MWh": ("energy", 1000),
        "MJ": ("energy", 1 / 3.6),
        "GJ": ("energy", 1000 / 3.6),
        "m3": ("volume", 1),
        "m³": ("volume", 1),
    }
    if denom != target_unit:
        if (
            denom not in scale
            or target_unit not in scale
            or scale[denom][0] != scale[target_unit][0]
        ):
            raise ValueError(f"Incompatible unit {denom} → {target_unit}")
        factor = scale[target_unit][1] / scale[denom][1]
    else:
        factor = 1
    exchange = 1
    if code != currency:
        rates = {**fx, "USD": 1}
        if not all(number(rates.get(k)) and rates[k] > 0 for k in (code, currency)):
            raise ValueError(f"Missing USD-per-currency rate for {code} or {currency}")
        exchange = rates[code] / rates[currency]
    return quote["value"] * factor * exchange, dict(unit_factor=factor, fx_factor=exchange)


def project_file(base, scenario, entries):
    analysis = deepcopy(TEMPLATE["analysis"])
    for section in analysis.values():
        if isinstance(section, dict):
            section["run"] = False
            for k in ("plants", "cases"):
                if k in section:
                    section[k] = []
    analysis["monte_carlo"]["plot_args"]["label"] = ""
    analysis["levelized_cost"]["run"] = True
    analysis["additional_capex"] = base.get("analysis", {}).get("additional_capex", False)
    return dict(
        project=dict(
            name=f'{base["project"]["name"]} / {scenario["region"]} {scenario["year"]}',
            description=(
                "Engineering estimate. See resolution.json for assumptions. "
                if any(
                    e.get("category") == "Other" and e.get("name") == "Estimated installed capital"
                    for entry in entries
                    for e in entry.get("equipment", [])
                    if isinstance(e, dict)
                )
                else ""
            )
            + "Partial localization. Technical and investment basis retained. See resolution.json.",
        ),
        active_plant=0,
        plants=entries,
        analysis=analysis,
        output=dict(save_json=True, save_plots=False, plot_format="png", dpi=300),
    )


def resolve(base, indices, options, details, financial):
    results = []
    for opt in options:
        scenario = opt["scenario"]
        fx = {**(scenario.get("fx") or {}), **opt.get("fx", {})}
        for idx in indices:
            entry = deepcopy(base["plants"][idx])
            c = entry["plant"]
            streams = c.get("variable_opex_inputs") or {}
            route = entry["name"]
            configuration = details.get(str(idx), {})
            volumes = configuration.get("units", {})
            main_unit = configuration.get("product_unit")
            audit = []
            gaps = []
            fixes = []
            currency = c.get("currency")
            if not streams:
                gaps.append("No variable operating inputs")
            if not currency and configuration.get("currency"):
                currency = c["currency"] = configuration["currency"]
                fixes.append("Base currency confirmed in route settings: " + currency)
            if not currency:
                gaps.append("Base capital currency")
            if not main_unit:
                gaps.append("Main product quantity unit")
            for key in ("interest_rate", "project_lifetime", "tax_rate"):
                if key in financial:
                    audit.append(
                        dict(
                            field=key,
                            source="financial_template",
                            original=c.get(key),
                            final=financial[key],
                        )
                    )
                    c[key] = financial[key]
            if c.get("tax_rate") is None:
                c["tax_rate"] = 0
                fixes.append(
                    "Tax set to zero for pre-tax LCOP only. No financial returns reported."
                )
            for key in ("interest_rate", "project_lifetime", "plant_utilization", "tax_rate"):
                if not number(c.get(key)):
                    gaps.append(key)
            if number(c.get("plant_utilization")) and not 0 < c["plant_utilization"] <= 1:
                gaps.append("Plant utilization outside (0, 1]")
            if number(c.get("project_lifetime")) and (
                int(c["project_lifetime"]) != c["project_lifetime"]
                or not 1 <= c["project_lifetime"] <= 200
            ):
                gaps.append("Project lifetime must be 1–200 whole years")
            if financial:
                c.pop("project_uncertainties", None)
            for equip in entry.get("equipment", []):
                if (
                    isinstance(equip, dict)
                    and equip.get("purchased_cost")
                    and not equip.get("category")
                    and all(
                        number(equip.get(k))
                        for k in (
                            "erection_factor",
                            "piping_factor",
                            "instrumentation_factor",
                            "electrical_factor",
                            "civil_factor",
                            "structural_factor",
                            "lagging_factor",
                            "material_factor",
                        )
                    )
                ):
                    equip["category"] = "Reported system"
                    fixes.append(
                        "Descriptive category for quoted equipment with explicit installation factors: "
                        + str(equip.get("name"))
                    )
            if not entry.get("equipment"):
                gaps.append("Equipment or usable capital basis")
            for key in ("country", "region", "process_type"):
                if not c.get(key):
                    gaps.append(key + " (base cost basis)")
            hourly = c.get("operator_hourly_rate")
            if not number(hourly.get("rate") if isinstance(hourly, dict) else hourly):
                gaps.append("Operator hourly rate (base cost basis)")
            products = c.get("plant_products") or {}
            if not products:
                gaps.append("Main product and production")
            for j, (key, s) in enumerate(products.items()):
                if (
                    not number(s.get("production"))
                    or s["production"] < 0
                    or (j == 0 and s["production"] == 0)
                ):
                    gaps.append(f"{key}: production")
                if not number(s.get("price")):
                    if j == 0:
                        s["price"] = 0
                        fixes.append(
                            f"{key}: zero selling price used only for LCOP execution. Do not interpret revenue or profitability."
                        )
                    else:
                        gaps.append(f"{key}: coproduct price")
            electric = [
                s.get("consumption") * (1000 if volumes.get(k) == "MWh" else 1)
                if number(s.get("consumption"))
                else None
                for k, s in streams.items()
                if commodity(k) == "electricity"
            ]
            mwh = (
                sum(electric) * 365 * c["plant_utilization"] / 1000
                if electric
                and all(number(x) for x in electric)
                and number(c.get("plant_utilization"))
                and all(
                    volumes.get(k) in ("kWh", "MWh")
                    for k in streams
                    if commodity(k) == "electricity"
                )
                else None
            )
            for k, s in streams.items():
                amount = s.get("consumption")
                if not volumes.get(k):
                    gaps.append(k + ": confirm quantity unit")
                if not number(amount) or amount < 0:
                    gaps.append(f"{k}: operating-day consumption")
                item = commodity(k)
                unit = volumes.get(k)
                decision = dict(
                    field=k,
                    item=item,
                    original=s.get("price"),
                    target_unit=f"{currency}/{unit}" if unit else None,
                    consumption=amount,
                    source="missing",
                    final=None,
                )
                override = opt.get("overrides", {}).get(item)
                candidates = [r for r in opt["prices"] if r["item"] == item]
                chosen = opt.get("quotes", {}).get(item)
                if item == "electricity" and scenario["library"] == "CN" and opt.get("auto_match") and not chosen and not override:
                    preferred = preferred_cn_tariff(candidates)
                    if preferred:
                        chosen = preferred["id"]
                        decision["automatic_tariff_rule"] = "Commercial · two-part · 110 kV when available; otherwise highest workbook coverage rank"
                if (
                    item == "electricity"
                    and scenario["library"] == "CN"
                    and not chosen
                    and not override
                    and candidates
                ):
                    decision["reason"] = "Choose a tariff explicitly"
                if item == "electricity" and scenario["library"] == "EU":
                    candidates = [
                        r for r in candidates if mwh is not None and r.get("band") == band(mwh)
                    ]
                    decision.update(annual_mwh=mwh, band=band(mwh) if mwh is not None else None)
                if chosen:
                    candidates = [r for r in candidates if r["id"] == chosen]
                decision["candidates"] = candidates
                decision["requested_quote"] = chosen
                compatible = item == "electricity" or opt.get("proxies", {}).get(item)
                quote = override or (
                    candidates[0]
                    if len(candidates) == 1 and compatible and not decision.get("reason")
                    else None
                )
                if quote is not None:
                    try:
                        if not currency or not unit:
                            raise ValueError("Missing base currency or consumption unit")
                        price, factors = quote_price(quote, unit, currency, fx)
                        decision.update(
                            final=price,
                            source="user_override" if override else "database",
                            quote=quote,
                            adjustments=factors,
                            proxy=opt.get("proxies", {}).get(item),
                            fx_source=opt.get("fx_note") or scenario.get("fx_source"),
                        )
                    except ValueError as exc:
                        decision.update(reason=str(exc))
                elif chosen and not candidates:
                    decision.update(
                        reason="Selected quote does not match this route or tariff band"
                    )
                elif candidates and not compatible:
                    decision.update(reason="Confirm compatibility or define a price proxy")
                elif len(candidates) > 1:
                    decision.update(reason="Choose a tariff or quote explicitly")
                if decision["final"] is None and chosen and not override:
                    gaps.append(f"{k}: verify the selected quote")
                elif (
                    decision["final"] is None
                    and not override
                    and opt.get("retain_base")
                    and number(s.get("price"))
                    and not decision.get("reason", "").startswith("Choose")
                ):
                    decision.update(final=s["price"], source="retained_base")
                if decision["final"] is None:
                    gaps.append(f"{k}: price. {decision.get('reason','No compatible quotation')}")
                else:
                    s["price"] = decision["final"]
                    if decision["source"] != "retained_base":
                        s.pop("price_uncertainty", None)
                audit.append(decision)
            costs = [
                d
                for d in audit
                if number(d.get("consumption"))
                and number(d.get("final"))
                and d["consumption"] * d["final"] >= 0
            ]
            known = sum(d["consumption"] * d["final"] for d in costs)
            database = sum(
                d["consumption"] * d["final"] for d in costs if d["source"] == "database"
            )
            coverage = dict(
                database_share_of_known=database / known if known else None,
                known_nonnegative_items=len(costs),
                total_items=len(streams),
            )
            results.append(
                dict(
                    reference=configuration.get("reference"),
                    coverage=coverage,
                    scenario=scenario,
                    index=idx,
                    route=route,
                    entry=entry,
                    gaps=gaps,
                    decisions=audit,
                    notes=fixes,
                    product=next(iter(products), None),
                    unit=f"{currency}/{main_unit}" if currency and main_unit else None,
                )
            )
    return results


def verify_reference(row, metrics):
    """Compare optional paper references for review, without blocking LCOP.

    A scenario's OpenPyTEA result is usable when the calculation itself
    succeeds. Reference values remain useful audit information, but their
    configured tolerance no longer changes the scenario status.
    """
    ref = row.get("reference")
    if not ref:
        return []
    c = row["entry"]["plant"]
    days = 365 * c["plant_utilization"]
    actual = {
        "annual_production": days * c["plant_products"][row["product"]]["production"],
        "capex": metrics["capex"],
        "fixed_opex": metrics["fixed_opex"],
    }
    expected = {k: ref[k] for k in actual if k in ref}
    for key, amount in ref.get("annual_input_costs", {}).items():
        expected["base cost " + key] = amount
        decision = next(
            (d for d in row["decisions"] if d["field"] == key and "consumption" in d), None
        )
        actual["base cost " + key] = (
            decision["original"] * decision["consumption"] * days
            if decision and number(decision["original"])
            else None
        )
    checks = []
    for key, value in expected.items():
        actual_value = actual.get(key)
        checks.append({
            "metric": key,
            "expected": value,
            "actual": actual_value,
            "absolute_error": abs(actual_value - value) if number(actual_value) else None,
            "relative_error": ((actual_value - value) / value) if number(actual_value) and value else None,
            "configured_tolerance": ref.get("absolute_tolerance"),
            "status": "review" if not number(actual_value) or actual_value != value else "exact",
        })
    return checks


def execute(base, rows):
    """Run each scenario as one multi-plant OpenPyTEA project."""
    groups = {}
    for row in rows:
        row["status"] = "blocked"
        row.pop("result", None)
        row.pop("error", None)
        groups.setdefault(row["scenario"]["id"], []).append(row)
    for group in groups.values():
        ready = [row for row in group if not row["gaps"]]
        if not ready:
            continue
        def run_rows(selected):
            p = project_file(base, selected[0]["scenario"], [row["entry"] for row in selected])
            with tempfile.TemporaryDirectory(prefix="tea-scenario-") as folder:
                filename = Path(folder) / "project.json"
                filename.write_text(dump(p), encoding="utf8")
                run_openpytea(filename, output_dir=folder)
                return {
                    path.stem.removesuffix("_plant_results"): json.loads(path.read_text(encoding="utf8"))
                    for path in Path(folder).glob("**/*_plant_results.json")
                }

        try:
            try:
                results = run_rows(ready)
            except Exception:
                # Keep independent routes usable if one plant prevents a combined run.
                results = {}
                for row in ready:
                    try:
                        results.update(run_rows([row]))
                    except Exception as exc:
                        row.update(status="failed", error=str(exc))
            for row in ready:
                if row["status"] == "failed":
                    continue
                safe_name = "".join(
                    "_" if char in '/\\:*?\"<>|' or ord(char) < 32 else char
                    for char in row["route"]
                ).strip() or "plant"
                if safe_name not in results:
                    row.update(status="failed", error="OpenPyTEA did not return plant results")
                    continue
                try:
                    metrics = extract_metrics(results[safe_name])
                    reference_checks = verify_reference(row, metrics)
                    if not all(number(x) for x in metrics.values()):
                        raise ValueError("Non-finite LCOP")
                    row.update(status="completed", result=metrics)
                    if reference_checks:
                        row["reference_checks"] = reference_checks
                        row["reference_review"] = any(c["status"] == "review" for c in reference_checks)
                except Exception as exc:
                    row.update(status="failed", error=str(exc))
        except Exception as exc:
            for row in ready:
                if row["status"] not in ("completed", "failed"):
                    row.update(status="failed", error=str(exc))
    return rows


def extract_metrics(plant):
    return dict(
        lcop=float(plant["metrics"]["levelized_cost"]),
        capex=float(plant["capital_costs"]["fixed_capital"]),
        fixed_opex=float(plant["fixed_opex"]["total"]),
        variable_opex=float(plant["variable_opex"]["total"]),
    )


def artifacts(base, rows, metadata=None):
    f = io.BytesIO()
    with zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("resolution.json", dump(dict(metadata=metadata or {}, runs=rows)))
        stream = io.StringIO()
        writer = csv.writer(stream)
        writer.writerow(["route", "library", "region", "year", "status", "lcop", "unit", "gaps"])
        z.writestr(
            "README.md",
            "# LCOP scenario runs\n\nPartial localization. Capital, wages and land keep their base basis. "
            "Scenario years label selected prices. Values can include nominal prices and costs from different years. "
            "Review resolution.json before using results.\n",
        )
        groups = {}
        for row in rows:
            s = row["scenario"]

            def safe(value):
                return (
                    "'" + value
                    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
                    else value
                )

            writer.writerow(
                [
                    safe(row["route"]),
                    s["library"],
                    safe(s["region"]),
                    s["year"],
                    row["status"],
                    row.get("result", {}).get("lcop"),
                    safe(row["unit"]),
                    safe(row.get("error") or " | ".join(row["gaps"])),
                ]
            )
            if row["status"] == "completed":
                groups.setdefault(s["id"], []).append(row)
        for i, group in enumerate(groups.values(), 1):
            z.writestr(
                f"scenario_{i}/project.json",
                dump(project_file(base, group[0]["scenario"], [r["entry"] for r in group])),
            )
        z.writestr("comparison.csv", stream.getvalue())
        for name, chart in svg(rows).items():
            z.writestr(name, chart)
    return f.getvalue()
