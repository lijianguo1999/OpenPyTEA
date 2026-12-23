"""D01 regional electricity + CO2 + activated-carbon price comparisons.

build: extract the supplied workbook, or rebuild from source_snapshot.json.
run: execute native JSON inputs, verify, and generate comparative results.
"""

import argparse
from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
BASE = HERE.parent / "project.json"
REGIONS = [
    ("xinjiang", "新疆", "110千伏"),
    ("jiangsu", "江苏", "110千伏"),
    ("henan", "河南", "110千伏"),
    ("tianjin", "天津", "110千伏-220千伏(不含)"),
    ("shandong", "山东", "110-220千伏以下"),
]
TECHNOLOGIES = {
    "D01 Plasma with carbon bed": "等离子体碳床",
    "D01 Low-temperature electrolysis": "低温电解",
}
MAPPING = {
    "conversion_electricity": "electricity",
    "separation_electricity": "electricity",
    "CO₂_feed": "CO2",
    "solid_carbon_feed": "activated_carbon",
}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2,
                               allow_nan=False) + "\n", encoding="utf-8")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def require(value, message):
    if not value:
        raise AssertionError(message)


def equal(a, b, message, atol=1e-8):
    require(math.isclose(a, b, rel_tol=1e-10, abs_tol=atol), f"{message}: {a} != {b}")


def extract(workbook_path):
    from openpyxl import load_workbook

    workbook_path = Path(workbook_path).resolve()
    wb = load_workbook(workbook_path, read_only=True, data_only=True)
    sheet = wb["价格汇总"]
    headers = next(sheet.iter_rows(min_row=5, max_row=5, values_only=True))
    records = [(i, dict(zip(headers, values))) for i, values in
               enumerate(sheet.iter_rows(min_row=6, values_only=True), 6)]
    regions = []
    for slug, province, voltage in REGIONS:
        candidates = [(i, d) for i, d in records if d["省级地区"] == province and d["年份"] == 2024]
        selections = {
            "electricity": [(i, d) for i, d in candidates if d["数据类型"] == "电力"
                            and d["用电类别"] == "工商业用电" and d["计费制度"] == "两部制"
                            and d["电压等级"] == voltage],
            "CO2": [(i, d) for i, d in candidates if d["项目"] == "CO2"],
            "activated_carbon": [(i, d) for i, d in candidates if d["项目"] == "活性炭"],
            "CO_product_reference_not_applied": [(i, d) for i, d in candidates if d["项目"] == "一氧化碳"],
        }
        prices = {}
        for key, matches in selections.items():
            require(len(matches) == 1, f"Ambiguous/missing {province}/{key}")
            i, d = matches[0]
            unit = "CNY/kWh" if key == "electricity" else "CNY/kg"
            require(d["价格单位"] == unit, f"Wrong unit for {province}/{key}")
            require(isinstance(d["平均价"], (int, float)) and math.isfinite(d["平均价"])
                    and d["平均价"] > 0, f"Invalid price for {province}/{key}")
            if key == "electricity":
                require(d["2024覆盖天数"] == 366 and math.isclose(d["2024覆盖率"], 1),
                        f"Tariff not full-year: {province}")
            prices[key] = {"sheet": sheet.title, "row": i, "price_cell": f"H{i}",
                           "value_cny": d["平均价"], "unit": unit, "source_values": d}
        regions.append({"id": f"{slug}_2024", "province": province, "prices": prices})
    notes = [r[0] for r in wb["来源与口径"].iter_rows(min_row=8, max_row=17, values_only=True)]
    missing = [{"row": i, "values": list(r)} for i, r in
               enumerate(wb["来源与口径"].iter_rows(values_only=True), 1)
               if r[0] in ["固体碳", "去离子水", "工艺水", "活性炭"]]
    wb.close()
    write(HERE / "source_snapshot.json", {
        "workbook": str(workbook_path), "sha256": sha(workbook_path),
        "read_method": "Read-only cached values, no workbook modification or recalculation",
        "price_field": "平均价", "source_notes": notes,
        "coverage_evidence": missing, "regions": regions,
    })


def native_project(entries, name, directory):
    return {
        "project": {"name": name, "description": "D01 conditional price substitution. Original 2020 USD capital/fixed-cost basis retained; 2024-labelled regional electricity and chemical-price proxies applied. See README.zh-CN.md."},
        "active_plant": 0, "plants": entries,
        "analysis": {"levelized_cost": {"run": True}, "variable_opex": {"run": True},
                     "sensitivity": {"run": False}, "tornado": {"run": False},
                     "monte_carlo": {"run": False}},
        "output": {"directory": str(directory.relative_to(ROOT)), "save_json": True,
                   "save_plots": True, "plot_format": "png", "dpi": 160},
    }


def build(workbook_path, fx):
    require(math.isfinite(fx) and fx > 0, "Exchange rate must be positive")
    if workbook_path:
        extract(workbook_path)
    source, original = read(HERE / "source_snapshot.json"), read(BASE)
    require({p["name"] for p in original["plants"]} == set(TECHNOLOGIES), "Unexpected D01 technologies")
    scenarios = [{"id": "baseline", "province": "论文模型基准", "prices": {}}] + source["regions"]
    main, controls, records = [], [], []
    for scenario in scenarios:
        sid = scenario["id"]
        entries = []
        modes = ["full", "electricity_only"] if sid != "baseline" else ["baseline"]
        for mode in modes:
            for original_entry in original["plants"]:
                entry = deepcopy(original_entry)
                name = f"{entry['name']}__{sid}"
                if mode == "electricity_only":
                    name += "__electricity_only"
                entry["name"] = entry["plant"]["plant_name"] = name
                changes = []
                for field, source_key in MAPPING.items():
                    item = entry["plant"]["variable_opex_inputs"].get(field)
                    if item is None or mode == "baseline":
                        continue
                    if mode == "electricity_only" and source_key != "electricity":
                        continue
                    selected = scenario["prices"][source_key]
                    before, after = item["price"], selected["value_cny"] / fx
                    item["price"] = after
                    changes.append({"field": f"plant.variable_opex_inputs.{field}.price",
                                    "item": field, "source_key": source_key,
                                    "before_usd": before, "after_usd": after,
                                    "source_cny": selected["value_cny"], "source_unit": selected["unit"],
                                    "source_cell": f"{selected['sheet']}!{selected['price_cell']}",
                                    "match_type": "tariff" if source_key == "electricity" else "explicit_price_proxy"})
                record = {"plant_name": name, "technology": original_entry["name"],
                          "scenario_id": sid, "province": scenario["province"],
                          "mode": mode, "changes": changes}
                records.append(record)
                if mode == "electricity_only":
                    controls.append(entry)
                else:
                    entries.append(entry)
                    main.append(entry)
        write(HERE / "configs" / f"{sid}.json", native_project(
            entries, f"D01 / {sid}", HERE / "results" / sid))
    write(HERE / "project.json", native_project(main, "D01 — CN electricity and feedstock price scenarios",
                                               HERE / "results" / "run"))
    write(HERE / "controls" / "electricity_only.json", native_project(
        controls, "D01 — electricity-only controls", HERE / "results" / "electricity_only"))
    write(HERE / "scenario_manifest.json", {
        "base_config": str(BASE.relative_to(ROOT)), "base_sha256": sha(BASE),
        "source_sha256": source["sha256"], "cny_per_usd": fx,
        "fx_status": "test assumption, not an observed historical annual exchange rate",
        "price_year_label": 2024, "base_capital_and_fixed_cost_year": 2020,
        "interpretation": "Conditional substitution, not a harmonized 2024 investment estimate or historical profitability reconstruction",
        "regions": [{"id": s["id"], "province": s["province"]} for s in scenarios],
        "plants": records,
        "matching_decisions": [
            {"item": "conversion_electricity and separation_electricity", "action": "replace both with the same local tariff", "assumption": "constant-load two-part 110 kV tariff, energy charge only, no additional demand/capacity fees or grid connection investment"},
            {"item": "CO₂_feed", "action": "replace with CO2/liquid carbon dioxide price", "assumption": "liquid CO2 commodity price proxies pure feed gas price per kg; no extra transport, storage, vaporisation, purification losses/costs; equivalence unverified"},
            {"item": "solid_carbon_feed", "action": "replace with activated carbon price in plasma plant", "evidence": "Main paper line 201 identifies Charcoal, Activated, Norit, 450 USD/t", "assumption": "generic activated carbon price proxies Norit activated charcoal at unchanged consumption/reactivity; grade and carbon purity equivalence unverified"},
            {"item": "deionised_water", "action": "retain 14 USD/m3", "reason": "no deionised-water anchor; generic water cannot substitute"},
            {"item": "plant_products.CO.price", "action": "retain original zero placeholder; no profitability interpretation", "reason": "main product price does not enter LCOP; source CO quote has unverified grade/package/scale and is not a production cost"},
            {"item": "KOH", "action": "do not add net consumption", "evidence": "Main paper line 136 assumes recirculation and no net consumption"},
            {"item": "equipment, stack refurbishment, wages, land, all fixed OPEX", "action": "retain original common basis", "reason": "no compatible equipment BOM or regional quote; do not double count catalysts already covered by refurbishment"},
        ],
        "notes": [
            "Chemical 2024 prices are 2026 quotes used as normalized anchors, not historical 2024 transactions.",
            "CO2 prices are the same national fallback in all selected provinces; activated-carbon data contain both province and national fallback anchors.",
            "All scenario prices remain constant over modeled lifetime; no future price forecast is made.",
            "Country/region stay United States/Gulf Coast to freeze capital location basis, not to describe scenario geography.",
            "Original uncertainty fields are retained but not recalibrated; Monte Carlo and sensitivity are off.",
            "Core source and base input remain unchanged; comparison retains the existing LCOP timing convention, not paper UCOP annualization.",
        ],
    })
    print(f"Generated main project: {len(main)} plants; electricity-only controls: {len(controls)} plants.")


def run_cli(config_path, dest, env, log_path):
    with log_path.open("w", encoding="utf-8") as log:
        subprocess.run([sys.executable, "-m", "openpytea.cli", "run", str(config_path), "-o", str(dest)],
                       cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)


def load_output(dest, name):
    return read(dest / name / f"{name}_plant_results.json")


def run():
    manifest, base = read(HERE / "scenario_manifest.json"), read(BASE)
    require(sha(BASE) == manifest["base_sha256"], "Base changed; rebuild before running")
    originals = {p["name"]: p for p in base["plants"]}
    main = read(HERE / "project.json")
    controls = read(HERE / "controls" / "electricity_only.json")
    entries = {p["name"]: p for p in main["plants"] + controls["plants"]}
    require(len(entries) == len(manifest["plants"]), "Duplicate or missing names")
    for record in manifest["plants"]:
        entry = deepcopy(entries[record["plant_name"]])
        entry["name"] = entry["plant"]["plant_name"] = record["technology"]
        for change in record["changes"]:
            item = entry["plant"]["variable_opex_inputs"][change["item"]]
            equal(item["price"], change["source_cny"] / manifest["cny_per_usd"], "Currency conversion")
            item["price"] = change["before_usd"]
        require(entry == originals[record["technology"]], "Unrecorded model changes")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    env["MPLBACKEND"] = "Agg"
    cache = Path(tempfile.gettempdir()) / "openpytea-cn-mpl"
    cache.mkdir(exist_ok=True)
    env["MPLCONFIGDIR"] = str(cache)
    results_dir = HERE / "results"
    results_dir.mkdir(exist_ok=True)
    run_cli(HERE / "project.json", results_dir / "run", env, results_dir / "run.log")
    run_cli(HERE / "controls" / "electricity_only.json", results_dir / "electricity_only", env,
            results_dir / "electricity_only.log")
    outputs, rows, baseline = {}, [], {}
    for record in manifest["plants"]:
        name, tech = record["plant_name"], record["technology"]
        group = "electricity_only" if record["mode"] == "electricity_only" else "run"
        folder = results_dir / group / name
        output = load_output(results_dir / group, name)
        outputs[name] = output
        lcop = output["metrics"]["levelized_cost"]
        require(math.isfinite(lcop), "Non-finite LCOP")
        if record["mode"] == "baseline":
            baseline[tech] = output
        reference = baseline[tech]
        equal(output["capital_costs"]["fixed_capital"], reference["capital_costs"]["fixed_capital"], "Constant CAPEX")
        equal(output["fixed_opex"]["total"], reference["fixed_opex"]["total"], "Constant fixed OPEX")
        plant = originals[tech]["plant"]
        require(all(plant[k] == [1] for k in ["production_ramp", "fixed_opex_ramp", "variable_opex_ramp"]),
                "Independent checker expects flat D01 production and OPEX ramps")
        require(all(plant["fixed_opex_components"][k] == 0 for k in
                    ["patents_royalties", "distribution_selling_costs", "RnD_costs"]), "Unexpected cost-linked overhead")
        daily_product = plant["plant_products"]["CO"]["production"]
        contributions = {c["item"]: plant["variable_opex_inputs"][c["item"]]["consumption"]
                         / daily_product * (c["after_usd"] - c["before_usd"]) for c in record["changes"]}
        delta = lcop - reference["metrics"]["levelized_cost"]
        equal(delta, sum(contributions.values()), "Independent price x consumption LCOP delta")
        annual_delta = sum(contributions.values()) * daily_product * 365 * plant["plant_utilization"]
        equal(output["variable_opex"]["total"] - reference["variable_opex"]["total"], annual_delta,
              "Annual OPEX delta", atol=1e-6)
        analysis = read(folder / f"{name}_analysis_results.json")["results"]
        require(set(analysis) == {"levelized_cost", "variable_opex"}, "Unexpected analysis scope")
        components = analysis["levelized_cost"]["components"][0]
        equal(sum(components.values()), lcop, "LCOP component sum")
        for stem in analysis:
            require((folder / f"{name}_{stem}.png").exists(), "Missing plot")
        rows.append({**record, "lcop_usd_kg_co": lcop, "lcop_usd_t_co": lcop * 1000,
                     "delta_vs_base_usd_kg_co": delta,
                     "delta_percent": 100 * delta / reference["metrics"]["levelized_cost"],
                     "delta_contributions_usd_kg_co": contributions,
                     "lcop_components_usd_kg_co": components,
                     "annual_variable_opex_usd": output["variable_opex"]["total"]})
    lookup = {(r["scenario_id"], r["technology"], r["mode"]): r for r in rows}
    for row in rows:
        if row["mode"] == "full":
            control = lookup[row["scenario_id"], row["technology"], "electricity_only"]
            row["electricity_only_lcop_usd_kg_co"] = control["lcop_usd_kg_co"]
            row["extra_feedstock_delta_usd_kg_co"] = row["lcop_usd_kg_co"] - control["lcop_usd_kg_co"]
            feed_delta = sum(v for k, v in row["delta_contributions_usd_kg_co"].items() if "electricity" not in k)
            equal(row["extra_feedstock_delta_usd_kg_co"], feed_delta, "Electricity-only control reconciliation")
    with tempfile.TemporaryDirectory(prefix="d01_cn_isolated_") as temp:
        for scenario in manifest["regions"]:
            sid = scenario["id"]
            config_path = HERE / "configs" / f"{sid}.json"
            for entry in read(config_path)["plants"]:
                require(entry == entries[entry["name"]], "Standalone model mismatch")
            dest = Path(temp) / sid
            run_cli(config_path, dest, env, results_dir / f"check_{sid}.log")
            for entry in read(config_path)["plants"]:
                name = entry["name"]
                equal(load_output(dest, name)["metrics"]["levelized_cost"],
                      outputs[name]["metrics"]["levelized_cost"], "Standalone vs combined LCOP")
    require(sha(BASE) == manifest["base_sha256"], "Original configuration modified")
    write(results_dir / "lcop_comparison.json", {"unit": "USD/kg CO", "cny_per_usd": manifest["cny_per_usd"],
                                               "interpretation": manifest["interpretation"], "results": rows})
    write(results_dir / "verification.json", {
        "status": "passed", "main_plants": len(main["plants"]), "control_plants": len(controls["plants"]),
        "standalone_cli_runs": len(manifest["regions"]),
        "max_independent_delta_error_usd_kg": max(abs(r["delta_vs_base_usd_kg_co"] - sum(r["delta_contributions_usd_kg_co"].values())) for r in rows),
        "checks": ["Base SHA256 unchanged", "Only documented names/prices changed", "Currency conversion",
                   "Same tariff for conversion and separation", "Constant CAPEX and fixed OPEX",
                   "LCOP components sum", "Independent consumption x price delta", "Annual OPEX delta",
                   "Electricity-only vs full feedstock reconciliation", "Standalone vs combined results",
                   "All configured JSON and PNG outputs exist"],
        "core_sha256": {p: sha(ROOT / p) for p in ["src/openpytea/io.py", "src/openpytea/plant.py", "src/openpytea/analysis.py"]},
    })
    report(rows, manifest)
    print(f"Passed: {len(main['plants'])} main plants + {len(controls['plants'])} controls + {len(manifest['regions'])} standalone runs.")


def report(rows, manifest):
    cache = Path(tempfile.gettempdir()) / "openpytea-cn-mpl"
    cache.mkdir(exist_ok=True)
    os.environ.setdefault("MPLCONFIGDIR", str(cache))
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.font_manager import FontProperties

    # The existing science style lacks the Unicode subscript in CO₂.
    # Re-render only the affected cost figures from their exported values,
    # changing display text, not model keys or any numeric result.
    sys.path.insert(0, str(ROOT / "src"))
    from openpytea.plotting import plot_stacked_bar
    with plt.rc_context({"font.family": "DejaVu Sans", "text.usetex": False}):
        for row in rows:
            name = row["plant_name"]
            group = "electricity_only" if row["mode"] == "electricity_only" else "run"
            folder = HERE / "results" / group / name
            data = read(folder / f"{name}_analysis_results.json")["results"]["variable_opex"]
            data["display_labels"] = {k: v.replace("₂", "$_2$") for k, v in data["display_labels"].items()}
            fig, _ = plot_stacked_bar(data, show=False, figsize=(2.5, 2.5))
            fig.savefig(folder / f"{name}_variable_opex.png", dpi=160, bbox_inches="tight")
            plt.close(fig)
    matplotlib.rcdefaults()

    lookup = {(r["scenario_id"], r["technology"], r["mode"]): r for r in rows}
    techs = list(TECHNOLOGIES)
    source = read(HERE / "source_snapshot.json")
    lines = ["# D01 地区电力和原料价格情景", "", "单位：USD/kg CO。主结果同时替换转化电价、分离电价、CO₂进料价和等离子体活性炭进料价。",
             "固定投资、固定费用、工资、土地、耗量和产量沿用论文模型。去离子水缺少匹配价格，沿用原值。",
             f"假设汇率：1 USD = {manifest['cny_per_usd']:.2f} CNY。CO₂和活性炭采用报价代理，等级/供应边界等效性未验证。", "",
             "| 情景 | 等离子体碳床 | 低温电解 |", "|---|---:|---:|"]
    for s in manifest["regions"]:
        mode = "baseline" if s["id"] == "baseline" else "full"
        values = " | ".join(f"{lookup[s['id'], t, mode]['lcop_usd_kg_co']:.6f}" for t in techs)
        lines.append(f"| {s['province']} | {values} |")
    lines += ["", "![LCOP地区对比](lcop_comparison.png)", "", "## 替换价格与数据质量", "",
              "| 地区 | 电价 CNY/kWh | CO₂ CNY/kg | 活性炭 CNY/kg | 活性炭锚点 / 质量 |", "|---|---:|---:|---:|---|"]
    for s in source["regions"]:
        p = s["prices"]
        quality = p["activated_carbon"]["source_values"]
        lines.append(f"| {s['province']} | {p['electricity']['value_cny']:.6f} | {p['CO2']['value_cny']:.4f} | {p['activated_carbon']['value_cny']:.4f} | {quality['锚点类型']} / {quality['质量标记']} |")
    lines += ["", "CO₂报价在五地均为全国锚点替代，质量标记低，不产生省际原料价差；活性炭报价具有部分省级差异。化学品的2024标签来自2026报价归一锚点，不是真实2024成交价。", "",
              "## 仅换电价与扩大原料替换的对照", "",
              "| 地区 | 技术 | 仅换电价 LCOP | 电价+原料 LCOP | 新增原料替换影响 |", "|---|---|---:|---:|---:|"]
    for row in rows:
        if row["mode"] == "full":
            lines.append(f"| {row['province']} | {TECHNOLOGIES[row['technology']]} | {row['electricity_only_lcop_usd_kg_co']:.6f} | {row['lcop_usd_kg_co']:.6f} | {row['extra_feedstock_delta_usd_kg_co']:+.6f} |")
    lines += ["", "![成本增量分解](lcop_delta_breakdown.png)", "", "## 排序", ""]
    for tech in techs:
        ordered = sorted([r for r in rows if r["technology"] == tech and r["mode"] == "full"], key=lambda r: r["lcop_usd_kg_co"])
        lines.append(f"- {TECHNOLOGIES[tech]}：" + " < ".join(f"{r['province']}（{r['lcop_usd_kg_co']:.4f}）" for r in ordered))
    lines += ["", "## 解释范围", "",
              "这是固定论文工厂基准下的价格替换试验。未将论文2020美元投资及固定费用统一升级到2024价格年，因此不应称为完整的2024年中国工厂成本。",
              "电价为全年恒定负荷电量电费，不含需量/容量费；液体CO₂价格代理纯气体进料价格，不新增储运、气化及净化费用；通用活性炭代理原文Norit活性炭价格，假设反应表现和耗量不变。",
              "原文KOH循环使用且不计净消耗，未人为新增KOH费用。CO售价不属于生产成本，也不影响本模型LCOP，保留原占位值，不解读NPV或盈利性。",
              "保留既有首年资本折现约定。论文UCOP约为0.671/0.962 USD/kg，不能与此处框架基准0.6495/0.9292直接视为完全相同。",
              "敏感性和蒙特卡罗关闭；源输入的不确定性参数未按地区重估。", "",
              "12个主情景工厂、10个仅电价对照和6个独立配置运行通过；成本增量和单独/组合运行结果核对通过。",
              "[完整数值及逐项增量](lcop_comparison.json) · [验证记录](verification.json) · [输入与假设说明](../README.zh-CN.md)", ""]
    (HERE / "results" / "comparison.md").write_text("\n".join(lines), encoding="utf-8")
    font_path = Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")
    if font_path.exists():
        matplotlib.rcParams["font.family"] = FontProperties(fname=str(font_path)).get_name()
    matplotlib.rcParams["axes.unicode_minus"] = False
    regions = manifest["regions"][1:]
    fig, axes = plt.subplots(1, 2, figsize=(12, 5.3), sharey=True)
    for ax, tech in zip(axes, techs):
        values = [lookup[s["id"], tech, "full"]["lcop_usd_kg_co"] for s in regions]
        control = [lookup[s["id"], tech, "electricity_only"]["lcop_usd_kg_co"] for s in regions]
        x = list(range(len(regions)))
        bars = ax.bar([i + 0.18 for i in x], values, width=0.34, color="#158c82", label="电价 + 匹配原料")
        ax.bar([i - 0.18 for i in x], control, width=0.34, color="#a8bac8", label="仅换电价")
        ax.bar_label(bars, fmt="%.3f", padding=4, fontsize=9)
        ax.axhline(lookup["baseline", tech, "baseline"]["lcop_usd_kg_co"], color="#68717b", linestyle="--", label="论文模型基准")
        ax.set_xticks(x, [s["province"] for s in regions])
        ax.set_title(TECHNOLOGIES[tech])
        ax.set_ylabel("LCOP (USD/kg CO)")
        ax.grid(axis="y", alpha=0.18)
        ax.set_axisbelow(True)
        ax.spines[["top", "right"]].set_visible(False)
    handles, labels = axes[1].get_legend_handles_labels()
    fig.legend(handles, labels, fontsize=9, loc="upper center", bbox_to_anchor=(0.5, 0.925), ncol=3)
    axes[0].set_ylim(0, max(r["lcop_usd_kg_co"] for r in rows) * 1.19)
    fig.suptitle("D01：地区电价与原料代理价格的 LCOP 对比", fontsize=15)
    fig.text(0.5, 0.025, f"汇率假设 {manifest['cny_per_usd']:.2f} CNY/USD；固定投资/固定费用沿用论文基准；非完整地区建厂成本。", ha="center", fontsize=10)
    fig.tight_layout(rect=(0, 0.08, 1, 0.86))
    for suffix in ["png", "svg"]:
        fig.savefig(HERE / "results" / f"lcop_comparison.{suffix}", dpi=180)
    plt.close(fig)
    fig, axes = plt.subplots(1, 2, figsize=(12, 5.4), sharey=True)
    groups = [("电力", ["conversion_electricity", "separation_electricity"], "#4388b5"),
              ("活性炭", ["solid_carbon_feed"], "#d89738"), (r"CO$_2$", ["CO₂_feed"], "#158c82")]
    for ax, tech in zip(axes, techs):
        positive, negative = [0.0] * len(regions), [0.0] * len(regions)
        for label, fields, color in groups:
            values = [sum(lookup[s["id"], tech, "full"]["delta_contributions_usd_kg_co"].get(k, 0) for k in fields) for s in regions]
            bottoms = [positive[i] if v >= 0 else negative[i] for i, v in enumerate(values)]
            ax.bar(range(len(regions)), values, bottom=bottoms, label=label, color=color, width=0.65)
            for i, v in enumerate(values):
                if v >= 0:
                    positive[i] += v
                else:
                    negative[i] += v
        ax.axhline(0, color="#68717b", linewidth=0.8)
        ax.set_xticks(range(len(regions)), [s["province"] for s in regions])
        ax.set_title(TECHNOLOGIES[tech])
        ax.set_ylabel("Δ LCOP (USD/kg CO)")
        ax.grid(axis="y", alpha=0.18)
        ax.set_axisbelow(True)
        ax.spines[["top", "right"]].set_visible(False)
    axes[1].legend(loc="upper left")
    fig.suptitle("相对论文模型基准：各替换成本对 LCOP 的贡献", fontsize=15)
    fig.text(0.5, 0.025, "图中增量 = 地区电价及原料情景 − 论文模型基准；正负贡献分别堆叠，精确数值见结果 JSON。", ha="center", fontsize=10)
    fig.tight_layout(rect=(0, 0.08, 1, 0.93))
    for suffix in ["png", "svg"]:
        fig.savefig(HERE / "results" / f"lcop_delta_breakdown.{suffix}", dpi=180)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build_parser = sub.add_parser("build")
    build_parser.add_argument("--workbook", type=Path)
    build_parser.add_argument("--cny-per-usd", type=float, default=7.2)
    sub.add_parser("run")
    args = parser.parse_args()
    if args.command == "build":
        build(args.workbook, args.cny_per_usd)
    else:
        run()
