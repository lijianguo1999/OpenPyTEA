"""Opt-in engineering estimates, scoped to a calculation copy of the paper draft."""
import hashlib
from copy import deepcopy
from .catalog import number

BREX_SHA = "245f4ca5699c036392dfbc9923aee75151cc1b9a5a9a812bc40b819de0812415"
# Reference costs in USD per tonne of step feed (BREX figures 3a, 4a, 4e).
# Capital fractions and consumptions follow examples/input_configs/case_brex/README.zh-CN.md.
STEPS = {
    "pre": (554.2, 0.47, {"electricity": 500}),
    "wet": (1151.1, 0.24, {"electricity": 250, "硫酸": 900, "caustic": 300, "lime": 100}),
    "pyro": (1945.4, 0.43, {"electricity": 1200, "硫酸": 350, "caustic": 150, "lime": 80, "gas": 25}),
}
CNY = {"electricity": 0.60, "硫酸": 1.7585, "caustic": 2.30, "lime": 0.732, "gas": 6.5578}
FIXED = (
    "supervision_costs direct_salary_overhead laboratory_charges maintenance_costs "
    "taxes_insurance_costs rent_of_land_costs environmental_charges operating_supplies "
    "interest_working_capital patents_royalties distribution_selling_costs RnD_costs"
).split()


def brex_estimate(entry, details):
    c = entry["plant"]
    streams = c.get("variable_opex_inputs") or {}
    if entry.get("equipment") or c.get("plant_products") or len(streams) != 1:
        return []
    feed = next(iter(streams))
    if feed.lower().replace("_", " ") not in ("battery packs", "battery pack"):
        return []
    daily = streams[feed].get("consumption")
    if not number(daily) or daily <= 0 or not number(c.get("plant_utilization")):
        return []
    name = entry["name"].lower()
    if "湿法" in name or "hydrometall" in name:
        steps = [("pre", 1), ("wet", 0.5)]
    elif "火法" in name or "pyrometall" in name:
        if "直接" in name or "direct" in name:
            steps = [("pyro", 1)]
        elif "预处理" in name or "pretreat" in name:
            steps = [("pre", 1), ("pyro", 0.5)]
        else:
            return []
    else:
        return []
    units = details.setdefault("units", {})
    if (
        details.get("product_unit") not in ("", None, "t")
        or units.get(feed) not in ("", None, "t")
        or c.get("currency") not in (None, "USD")
        or details.get("currency") not in ("", None, "USD")
        or any(
            c.get(k)
            for k in ("fixed_opex_components", "fixed_capital_components", "operators_hired")
        )
        or (c.get("operator_hourly_rate") or {}).get("rate") is not None
    ):
        return []
    annual = daily * 365 * c["plant_utilization"]
    if abs(annual - 10000) > 1:
        return []
    notes = [
        "BREX 工程估算，按每吨电池包处理服务计价，回收品销售收入不抵扣。采用中国 NMC811 参考配置，非论文完整路线实测。",
        "按论文 10% 折现率与 10 年寿命从年化资本反推投资。其余费用含工资，合并计入管理费用，按建设后满负荷处理。设备年份仅用于冻结成本。",
    ]
    if len(steps) > 1:
        notes.append("假设黑粉收率 50%，下游单位处理成本不随规模变化。")
    if steps == [("pre", 1), ("pyro", 0.5)]:
        notes.append("高不确定性：缺少黑粉火法成本，以直接火法每吨电池包成本及单耗代理每吨黑粉。")
    capital = operating = 0
    usage = {}
    for key, scale in steps:
        total, share, items = STEPS[key]
        notes.append(f"{key} 参考成本 {total} USD/t，资本占比按 {share:.0%} 估算，折算系数 {scale}。")
        capital += scale * total * share
        operating += scale * total * (1 - share)
        for k, q in items.items():
            usage[k] = usage.get(k, 0) + q * scale
    residual = operating - sum(CNY[k] * q / 7.2 for k, q in usage.items())
    entry["equipment"] = [
        dict(
            name="Estimated installed capital",
            param=0,
            process_type="Solids",
            category="Other",
            type="Installed plant",
            material="Carbon steel",
            purchased_cost=capital * annual * (1 - 1.1**-10) / 0.1,
            cost_year=2024,
            target_year=2024,
            material_factor=1,
            erection_factor=0,
            instrumentation_factor=0,
            piping_factor=0,
            electrical_factor=0,
            civil_factor=0,
            structural_factor=0,
            lagging_factor=0,
        )
    ]
    defaults = dict(
        currency="USD",
        country="China",
        region="indigenous",
        process_type="Solids",
        loc_factor=1,
        interest_rate=0.1,
        project_lifetime=10,
        working_capital=0,
        operators_hired=0,
        capex_ramp=[1],
        production_ramp=[1],
        fixed_opex_ramp=[1],
        variable_opex_ramp=[1],
    )
    for k, v in defaults.items():
        if c.get(k) is None:
            c[k] = v
    c["project_lifetime"] += 1
    c["production_ramp"] = [0, 1]
    c.pop("fixed_opex_ramp", None)
    c.pop("variable_opex_ramp", None)
    notes.append("首期建设，随后按提取的运营年数满负荷运行，项目期包含建设期。")
    c.update(
        operator_hourly_rate={"rate": 0},
        fixed_capital_components=dict(osbl=0, dne=0, contingency=0),
        fixed_opex_components={
            **dict.fromkeys(FIXED, 0),
            "general_plant_overhead": annual * residual,
        },
        plant_products={"battery packs processed": {"production": daily, "price": 0}},
    )
    if streams[feed].get("price") is None:
        streams[feed]["price"] = 0
        notes.append("处理服务边界排除电池包采购，进料价按零。")
    details["product_unit"] = "t"
    units[feed] = "t"
    for k, q in usage.items():
        units[k] = "kWh" if k == "electricity" else "kg"
        streams[k] = dict(consumption=daily * q, price=CNY[k] / 7.2)
        notes.append(
            f"假设 {k} 单耗 {q:g} {units[k]}/t，参考单价 {CNY[k]} CNY/{units[k]}，基准汇率 7.20 CNY/USD。"
        )
    return notes


def estimate_paper(request, task, store, base):
    if not request.get("estimate") or task.get("mode") == "strict" or not task.get("files"):
        return base, {}
    path = store.root / task["id"] / task["files"][0]["id"]
    if hashlib.sha256(path.read_bytes()).hexdigest() != BREX_SHA:
        return base, {}
    base = deepcopy(base)
    notes = {}
    for i in request["indices"]:
        detail = request["route_details"].setdefault(str(i), {})
        info = brex_estimate(base["plants"][i], detail)
        if info:
            notes[i] = info
    return base, notes


def supplement_units(settings, project, rows):
    """Merge quantity evidence into empty settings without replacing user units."""
    for i, entry in enumerate(project["plants"]):
        detail = settings.setdefault(str(i), {})
        units = detail.setdefault("units", {})
        c = entry["plant"]
        for name in c["variable_opex_inputs"]:
            units.setdefault(name, "")
        for row in rows:
            path = row["path"].split("/")
            if len(path) != 7 or path[2] != str(i) or path[3] != "plant":
                continue
            unit = row.get("unit")
            if not isinstance(unit, str):
                continue
            unit = unit.strip().removesuffix("/day").removesuffix("/d")
            if not unit or "/" in unit:
                continue
            key = path[5].replace("~1", "/").replace("~0", "~")
            if (
                path[4] == "variable_opex_inputs"
                and path[6] == "consumption"
                and not units.get(key)
            ):
                units[key] = unit
            if (
                path[4] == "plant_products"
                and path[6] == "production"
                and key == next(iter(c["plant_products"]), None)
                and not detail.get("product_unit")
            ):
                detail["product_unit"] = unit


def baseline(project, details):
    """Test every plant using only the completed base inputs, before regional prices."""
    from .engine import resolve, execute

    option = dict(
        scenario=dict(id="base", library="Custom", region="Base", year=""),
        prices=[],
        retain_base=True,
    )
    rows = resolve(project, range(len(project["plants"])), [option], details, {})
    return execute(project, rows)


def setup_estimated_project(project):
    project["analysis"]["levelized_cost"]["run"] = True
    project["output"].update(save_json=True, save_plots=False)
    project["project"]["description"] = (
        "Engineering estimates for pre-tax LCOP. See assumptions. "
        + project["project"]["description"]
    )


def calibrated_version(t, store):
    """Create a separate version only for a matching full set of empty BREX routes."""
    from app.extraction.service import version

    old = t["versions"][-1]
    source = old["project"]
    indices = list(range(len(source["plants"])))
    settings = deepcopy(
        old.get("scenario_settings") or dict(scenarios=[], finance={}, route_details={})
    )
    settings.update(indices=indices, estimate=True)
    project, notes = estimate_paper(settings, t, store, source)
    if len(notes) != len(indices):
        return None
    for entry in project["plants"]:
        if entry["plant"].get("tax_rate") is None:
            entry["plant"]["tax_rate"] = 0
    setup_estimated_project(project)
    report = "## 工程代理值与处理边界\n\n仅用于税前处理成本。未报告的税率暂置零。保留原论文草稿，原名中的占位代表路线族。\n"
    for i, items in notes.items():
        report += (
            "\n### "
            + project["plants"][i]["name"]
            + "\n\n"
            + "\n".join("- " + item for item in items)
            + "\n"
        )
    candidate = version(t, project, "BREX · 工程代理补全", report)
    for row in candidate["provenance"]:
        if row["type"] == "user_input" and row.get("basis") == candidate["title"]:
            row["type"] = "engineering_assumption"
            row["basis"] = "代理值，见本版本工程估算说明与 BREX 图 3a、4a、4e。"
    for option in settings["scenarios"]:
        option["retain_base"] = True
        if option["id"].startswith("CN:"):
            if "CNY" not in option.setdefault("fx", {}):
                option["fx"]["CNY"] = 1 / 7.2
                option["fx_note"] = "Assumed 7.20 CNY/USD"
            option.setdefault("proxies", {}).setdefault(
                "硫酸", "Estimated acid price proxy; grade unverified"
            )
    candidate.update(scenario_settings=settings, estimated=True)
    return candidate


def record_base_trials(candidate, rows):
    trials = [
        {k: r.get(k) for k in ("route", "status", "result", "gaps", "error", "unit", "product")}
        for r in rows
    ]
    ok = not candidate["validation"]["gaps"] and all(r["status"] == "completed" for r in rows)
    candidate["validation"].update(calculated=ok, base_trials=trials)
    return ok
