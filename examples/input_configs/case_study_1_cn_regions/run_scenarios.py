"""Build native regional inputs, run OpenPyTEA, and verify LCOP comparisons.

Run from any directory with the repository's Python dependencies available.
The saved source_snapshot.json makes rebuilds independent of the original XLSX.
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
ROOT = HERE.parents[2]
BASE = HERE.parent / "case_study_1" / "project.json"
REGIONS = [
    ("xinjiang", "新疆", "110千伏"),
    ("jiangsu", "江苏", "110千伏"),
    ("henan", "河南", "110千伏"),
    ("tianjin", "天津", "110千伏-220千伏(不含)"),
    ("shandong", "山东", "110-220千伏以下"),
]
TECH_LABELS = {
    "Water Electrolysis": "水电解",
    "Methane Pyrolysis": "甲烷热解",
    "Steam Reforming": "蒸汽重整",
}


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2,
                               allow_nan=False) + "\n", encoding="utf-8")


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def extract_source(workbook_path):
    from openpyxl import load_workbook

    workbook_path = Path(workbook_path).resolve()
    wb = load_workbook(workbook_path, read_only=True, data_only=True)
    sheet = wb["价格汇总"]
    headers = next(sheet.iter_rows(min_row=5, max_row=5, values_only=True))
    records = [(i, dict(zip(headers, row))) for i, row in
               enumerate(sheet.iter_rows(min_row=6, values_only=True), 6)]
    selected = []
    for slug, province, voltage in REGIONS:
        matches = [(i, r) for i, r in records
                   if r["数据类型"] == "电力" and r["年份"] == 2024
                   and r["省级地区"] == province
                   and r["用电类别"] == "工商业用电"
                   and r["计费制度"] == "两部制" and r["电压等级"] == voltage]
        if len(matches) != 1:
            raise ValueError(f"Expected one tariff for {province}, found {len(matches)}")
        row_number, row = matches[0]
        if (row["价格单位"] != "CNY/kWh"
                or not math.isclose(row["2024覆盖率"], 1.0)
                or row["2024覆盖天数"] != 366
                or not isinstance(row["平均价"], (int, float))
                or not math.isfinite(row["平均价"]) or row["平均价"] <= 0):
            raise ValueError(f"Invalid or incomplete tariff: {province}")
        selected.append({"scenario_id": f"{slug}_2024", "province": province,
                         "source_sheet": sheet.title, "source_row": row_number,
                         "price_cell": f"H{row_number}",
                         "source_values": row})
    notes = [row[0] for row in wb["来源与口径"].iter_rows(
        min_row=8, max_row=17, values_only=True)]
    wb.close()
    write_json(HERE / "source_snapshot.json", {
        "workbook_path": str(workbook_path), "workbook_sha256": digest(workbook_path),
        "read_method": "openpyxl read-only, data_only=True; existing cached values; no workbook edits",
        "selection": "2024; 工商业用电; 两部制; voltage band includes 110 kV; 366-day coverage",
        "source_notes": notes, "regions": selected,
    })


def build(workbook_path, fx):
    if not math.isfinite(fx) or fx <= 0:
        raise ValueError("cny-per-usd must be positive and finite")
    if workbook_path:
        extract_source(workbook_path)
    source = read_json(HERE / "source_snapshot.json")
    original = read_json(BASE)
    scenarios = [{"scenario_id": "baseline", "province": "原始基准",
                  "price_cny_kwh": None, "price_usd_kwh": 0.05}]
    for r in source["regions"]:
        price = r["source_values"]["平均价"]
        scenarios.append({"scenario_id": r["scenario_id"], "province": r["province"],
                          "price_cny_kwh": price, "price_usd_kwh": price / fx,
                          "source_sheet": r["source_sheet"], "source_row": r["source_row"],
                          "price_cell": r["price_cell"]})
    analysis = {"additional_capex": original["analysis"]["additional_capex"],
                "levelized_cost": {"run": True}, "variable_opex": {"run": True},
                "sensitivity": {"run": False}, "tornado": {"run": False},
                "monte_carlo": {"run": False}}
    combined, manifest = [], []
    for s in scenarios:
        entries = []
        for base in original["plants"]:
            entry = deepcopy(base)
            name = f"{base['name']}__{s['scenario_id']}"
            entry["name"] = entry["plant"]["plant_name"] = name
            old = entry["plant"]["variable_opex_inputs"]["electricity"]["price"]
            if s["scenario_id"] != "baseline":
                entry["plant"]["variable_opex_inputs"]["electricity"]["price"] = s["price_usd_kwh"]
            elif old != s["price_usd_kwh"]:
                raise ValueError("This comparison expects the original 0.05 USD/kWh baseline")
            entries.append(entry)
            manifest.append({**s, "plant_name": name, "technology": base["name"],
                             "original_price_usd_kwh": old,
                             "changed_economic_fields": [] if s["scenario_id"] == "baseline" else [
                                 "plant.variable_opex_inputs.electricity.price"]})
        config = {"project": {"name": f"Case study 1 / {s['scenario_id']}",
                               "description": "Electricity-price-only test; original capital, labor, land, feedstock and financial assumptions retained. See README.zh-CN.md."},
                  "active_plant": 0, "plants": entries, "analysis": deepcopy(analysis),
                  "output": {"directory": str((HERE / "results" / s["scenario_id"]).relative_to(ROOT)),
                             "save_json": True, "save_plots": True,
                             "plot_format": "png", "dpi": 160}}
        write_json(HERE / "configs" / f"{s['scenario_id']}.json", config)
        combined.extend(entries)
    config["project"] = {"name": "Case study 1 — CN regional electricity scenarios, 2024",
                         "description": f"5 regions x 3 technologies + 3 original baselines. Assumed FX: {fx} CNY/USD. Electricity-only, not a fully localized Chinese factory model."}
    config["plants"] = combined
    config["output"]["directory"] = str((HERE / "results" / "run").relative_to(ROOT))
    write_json(HERE / "project.json", config)
    write_json(HERE / "scenario_manifest.json", {
        "base_config": str(BASE.relative_to(ROOT)), "base_sha256": digest(BASE),
        "source_workbook_sha256": source["workbook_sha256"],
        "cny_per_usd": fx, "fx_status": "assumed test exchange rate, not a sourced 2024 annual rate",
        "calculation_currency": "USD", "main_product_unit": "kg H2",
        "scenarios": scenarios, "plants": manifest,
        "assumptions": [
            "Only electricity prices change. Wage and land costs remain included at the original common basis, not zeroed.",
            "Country/region retain United States/Gulf Coast solely to freeze the original capital cost basis; scenario geography is in the name and manifest.",
            "The tariff band is a common price test, not a validated grid connection design for each plant size.",
            "Tariffs assume constant load and exclude demand/capacity charges; source tax basis is retained.",
            "2024 average tariff is held constant in real terms throughout the modeled lifetime; this is not an electricity price forecast.",
            "Methane, water, cooling duty, hydrogen, solid carbon, disposal and CO2 fee assumptions remain from the original; natural gas is not silently substituted for methane.",
            "No chemical-price estimate is used in this test; initial adsorbent equipment costs are retained.",
            "Inherited uncertainty distributions are not recalibrated; Monte Carlo, sensitivity and tornado are explicitly disabled.",
            "Original lifetime, ramps/defaults, replacement schedule and cost factors are retained. Cost-based overhead can change when electricity cost changes.",
        ],
    })
    print(f"Generated {len(scenarios)} standalone configs and project.json ({len(combined)} plants).")


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def close(a, b, message, atol=1e-8):
    check(math.isclose(a, b, rel_tol=1e-10, abs_tol=atol), f"{message}: {a} != {b}")


def expected_delta(base_plant, price_delta):
    """Independent cash-cost check for this unchanged case-study model.

    Direct electricity follows production ramp; cost-based 2%+2%+3%
    overhead follows fixed-OPEX ramp. Both are discounted before dividing
    by discounted H2 production. This is a check, not the result generator.
    """
    check(not base_plant.get("fixed_opex_components"), "Verifier expects original overhead model")
    check(not base_plant.get("fixed_opex_factors"), "Verifier expects original overhead factors")
    check(base_plant.get("fixed_opex_ramp") is None
          and base_plant.get("variable_opex_ramp") is None
          and base_plant.get("fp", 1) == 1,
          "Verifier expects original OPEX ramps and multiplier")
    n = base_plant["project_lifetime"]
    ramp = base_plant.get("production_ramp") or [0, 0, 0.4, 0.8]
    ramp = ramp + [1.0] * (n - len(ramp))
    discounts = [(1 + base_plant["interest_rate"]) ** -(i + 1) for i in range(n)]
    production_weight = sum(r * d for r, d in zip(ramp, discounts))
    running = False
    fixed_weight = 0.0
    for r, d in zip(ramp, discounts):
        running = running or r > 0
        fixed_weight += d * running
    kwh_per_kg = (base_plant["variable_opex_inputs"]["electricity"]["consumption"]
                  / base_plant["plant_products"]["hydrogen"]["production"])
    return kwh_per_kg * price_delta * (1 + (0.07 / 0.93) * fixed_weight / production_weight)


def run():
    manifest = read_json(HERE / "scenario_manifest.json")
    check(digest(BASE) == manifest["base_sha256"], "Base changed; rebuild scenarios first")
    original = read_json(BASE)
    bases = {p["name"]: p for p in original["plants"]}
    config = read_json(HERE / "project.json")
    entries = {p["name"]: p for p in config["plants"]}
    check(len(entries) == len(manifest["plants"]), "Duplicate/missing plant names")
    for m in manifest["plants"]:
        entry = deepcopy(entries[m["plant_name"]])
        entry["name"] = entry["plant"]["plant_name"] = m["technology"]
        close(entry["plant"]["variable_opex_inputs"]["electricity"]["price"],
              m["price_usd_kwh"], "Price conversion")
        entry["plant"]["variable_opex_inputs"]["electricity"]["price"] = m["original_price_usd_kwh"]
        check(entry == bases[m["technology"]], "Unexpected non-price model change")

    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    env["MPLBACKEND"] = "Agg"
    cache = Path(tempfile.gettempdir()) / "openpytea-cn-mpl"
    cache.mkdir(exist_ok=True)
    env["MPLCONFIGDIR"] = str(cache)
    results_dir = HERE / "results"
    results_dir.mkdir(exist_ok=True)
    command = [sys.executable, "-m", "openpytea.cli", "run", str(HERE / "project.json"),
               "-o", str(results_dir / "run")]
    with (results_dir / "run.log").open("w", encoding="utf-8") as log:
        subprocess.run(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)

    rows, baseline_results = [], {}
    for m in manifest["plants"]:
        name = m["plant_name"]
        folder = results_dir / "run" / name
        result = read_json(folder / f"{name}_plant_results.json")
        analysis = read_json(folder / f"{name}_analysis_results.json")["results"]
        lcop = result["metrics"]["levelized_cost"]
        check(math.isfinite(lcop), "Non-finite LCOP")
        check(set(analysis) == {"levelized_cost", "variable_opex"}, "Unexpected analysis scope")
        components = analysis["levelized_cost"]["components"][0]
        close(sum(components.values()), lcop, "LCOP component reconciliation")
        if m["scenario_id"] == "baseline":
            baseline_results[m["technology"]] = result
        base = baseline_results[m["technology"]]
        delta = lcop - base["metrics"]["levelized_cost"]
        p = bases[m["technology"]]["plant"]
        dp = m["price_usd_kwh"] - m["original_price_usd_kwh"]
        predicted = expected_delta(p, dp)
        close(delta, predicted, "Independent discounted electricity/overhead delta")
        close(result["capital_costs"]["fixed_capital"], base["capital_costs"]["fixed_capital"], "Constant capital")
        close(result["fixed_opex"]["total"] - base["fixed_opex"]["total"],
              (result["variable_opex"]["total"] - base["variable_opex"]["total"]) * 0.07 / 0.93,
              "Cost-based overhead propagation", atol=1e-6)
        for key in base["fixed_opex"]:
            if "land" in key or "labor" in key:
                close(result["fixed_opex"][key], base["fixed_opex"][key], "Constant labor/land")
        for stem in ["levelized_cost", "variable_opex"]:
            check((folder / f"{name}_{stem}.png").is_file(), "Missing plot")
        rows.append({**m, "lcop_usd_kg_h2": lcop,
                     "lcop_cny_kg_h2_at_assumed_fx": lcop * manifest["cny_per_usd"],
                     "delta_lcop_usd_kg_h2": delta,
                     "delta_percent_vs_original": 100 * delta / base["metrics"]["levelized_cost"],
                     "independently_predicted_delta": predicted,
                     "annual_variable_opex_usd": result["variable_opex"]["total"],
                     "annual_fixed_opex_usd": result["fixed_opex"]["total"],
                     "lcop_components_usd_kg_h2": components})

    # Exercise all six standalone files through the public CLI, and compare
    # their results with the combined project. Outputs stay in a temp directory.
    with tempfile.TemporaryDirectory(prefix="openpytea_cn_isolated_") as temp:
        with (results_dir / "isolated_checks.log").open("w", encoding="utf-8") as log:
            for scenario in manifest["scenarios"]:
                sid = scenario["scenario_id"]
                standalone = read_json(HERE / "configs" / f"{sid}.json")
                for p in standalone["plants"]:
                    check(p == entries[p["name"]], "Standalone/combined model mismatch")
                dest = Path(temp) / sid
                subprocess.run([sys.executable, "-m", "openpytea.cli", "run",
                                str(HERE / "configs" / f"{sid}.json"), "-o", str(dest)],
                               cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
                for row in (r for r in rows if r["scenario_id"] == sid):
                    name = row["plant_name"]
                    isolated = read_json(dest / name / f"{name}_plant_results.json")
                    close(isolated["metrics"]["levelized_cost"], row["lcop_usd_kg_h2"], "Isolated/combined LCOP")
    for tech in bases:
        ordered = sorted((r for r in rows if r["technology"] == tech), key=lambda r: r["price_usd_kwh"])
        check(all(a["lcop_usd_kg_h2"] < b["lcop_usd_kg_h2"] for a, b in zip(ordered, ordered[1:])), "LCOP must increase with electricity price")
    check(digest(BASE) == manifest["base_sha256"], "Original input was changed")
    write_json(results_dir / "lcop_comparison.json", {"unit": "USD/kg H2", "cny_per_usd": manifest["cny_per_usd"], "results": rows})
    write_json(results_dir / "verification.json", {
        "status": "passed", "combined_plants": len(rows), "standalone_cli_runs": len(manifest["scenarios"]),
        "checks": ["Original input SHA256 unchanged", "Only names and electricity prices differ",
                   "CNY/kWh to USD/kWh conversion", "Standalone/combined LCOP equality",
                   "Finite LCOP and component sums", "Independent discounted cost-delta calculation",
                   "Capital/labor/land held constant", "Cost-linked overhead propagation",
                   "LCOP increases with electricity price", "All requested JSON and PNG outputs exist"],
        "max_delta_check_error_usd_kg": max(abs(r["delta_lcop_usd_kg_h2"] - r["independently_predicted_delta"]) for r in rows),
        "core_source_sha256": {p: digest(ROOT / p) for p in
                               ["src/openpytea/io.py", "src/openpytea/plant.py", "src/openpytea/analysis.py"]},
    })
    report(rows, manifest)
    print(f"Passed: {len(rows)} combined plants + {len(manifest['scenarios'])} standalone CLI runs. Results: {results_dir}")


def report(rows, manifest):
    cache = Path(tempfile.gettempdir()) / "openpytea-cn-mpl"
    cache.mkdir(exist_ok=True)
    os.environ.setdefault("MPLCONFIGDIR", str(cache))
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.font_manager import FontProperties

    lookup = {(r["scenario_id"], r["technology"]): r for r in rows}
    scenarios = manifest["scenarios"]
    techs = list(TECH_LABELS)
    lines = ["# 地区电价情景 LCOP 对比", "", "单位：USD/kg H₂。各地区仅替换电价；工资、土地及其他基准费用保留。",
             f"测试汇率：1 USD = {manifest['cny_per_usd']:.2f} CNY（假设）；2024 年两部制、110 kV 档电量电价，不含需量/容量费。", "",
             "| 情景 | 电价 CNY/kWh | 电价 USD/kWh | 水电解 | 甲烷热解 | 蒸汽重整 |",
             "|---|---:|---:|---:|---:|---:|"]
    for s in scenarios:
        price = "—" if s["price_cny_kwh"] is None else f"{s['price_cny_kwh']:.6f}"
        values = " | ".join(f"{lookup[s['scenario_id'], t]['lcop_usd_kg_h2']:.6f}" for t in techs)
        lines.append(f"| {s['province']} | {price} | {s['price_usd_kwh']:.6f} | {values} |")
    lines += ["", "![LCOP对比](lcop_comparison.png)", "", "## 相对原始电价基准的变化", "",
              "| 地区 | 技术 | LCOP变化 USD/kg H₂ | 变化比例 |", "|---|---|---:|---:|"]
    for r in rows:
        if r["scenario_id"] != "baseline":
            lines.append(f"| {r['province']} | {TECH_LABELS[r['technology']]} | {r['delta_lcop_usd_kg_h2']:+.6f} | {r['delta_percent_vs_original']:+.3f}% |")
    below = [s["province"] for s in scenarios if s["scenario_id"] != "baseline"
             and s["price_usd_kwh"] < scenarios[0]["price_usd_kwh"]]
    above = [s["province"] for s in scenarios if s["scenario_id"] != "baseline"
             and s["price_usd_kwh"] > scenarios[0]["price_usd_kwh"]]
    lines += ["", "## 结果解释与边界", "",
              "这是相同工厂在不同电量电价下的成本测试，不是完整的中国地区建厂成本。原始基准电价为 0.05 USD/kWh。",
              "水电解单位氢气耗电量为 47.04 kWh/kg，甲烷热解为 1.8992，蒸汽重整约 0.765867，因此水电解的地区差异最大。",
              "专利、销售和研发费用沿用基准中的成本比例公式，会随电费变化；工资和土地费没有地区调整。LCOP差值因此不只是耗电量×电价差。",
              f"按假设汇率折算，电价低于基准的地区：{'、'.join(below) or '无'}；高于基准的地区：{'、'.join(above) or '无'}。同一技术在本组地区的排序仅反映所选电价。",
              "LCOP是税前、扣除副产品收益后的主产品成本。甲烷热解仍使用原始固体碳售价及处置费。",
              "敏感性、龙卷风和蒙特卡罗本轮关闭；保留的原始不确定性参数不可直接解释为中国地区分布。",
              "", "## 验证", "", "全部18个工厂运行成功，6个独立配置与组合配置结果一致；独立折现电费及间接费用增量核对通过。",
              "详见 [verification.json](verification.json)、[原始数值](lcop_comparison.json) 和 [逐工厂输出](run/)。", ""]
    (HERE / "results" / "comparison.md").write_text("\n".join(lines), encoding="utf-8")
    font_path = Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")
    chinese = font_path.exists()
    if chinese:
        matplotlib.rcParams["font.family"] = FontProperties(fname=str(font_path)).get_name()
    matplotlib.rcParams["axes.unicode_minus"] = False
    fig, axes = plt.subplots(1, 3, figsize=(14, 5.4))
    palette = ["#8b929a", "#148c80", "#4388b5", "#4388b5", "#4388b5", "#4388b5"]
    labels = [s["province"] if chinese else s["scenario_id"].replace("_2024", "") for s in scenarios]
    for ax, tech in zip(axes, techs):
        values = [lookup[s["scenario_id"], tech]["lcop_usd_kg_h2"] for s in scenarios]
        bars = ax.bar(range(len(values)), values, color=palette, width=0.68)
        ax.bar_label(bars, fmt="%.3f", padding=4, fontsize=9)
        ax.set_xticks(range(len(values)), labels, rotation=25)
        ax.set_title(TECH_LABELS[tech] if chinese else tech)
        ax.set_ylabel(r"LCOP (USD/kg H$_2$)")
        ax.set_ylim(0, max(values) * 1.17)
        ax.axhline(values[0], color="#6f7680", linestyle="--", linewidth=1)
        ax.set_axisbelow(True)
        ax.grid(axis="y", alpha=0.18)
        ax.spines[["top", "right"]].set_visible(False)
    fig.suptitle("2024 年地区电价情景：同一技术的 LCOP 对比" if chinese else "2024 regional electricity-price scenarios", fontsize=16)
    note = (f"仅替换电价；1 USD = {manifest['cny_per_usd']:.2f} CNY（假设）；两部制 110 kV 档，不含需量/容量费。各子图纵轴独立。"
            if chinese else f"Electricity only; assumed FX {manifest['cny_per_usd']:.2f} CNY/USD; demand charges excluded; independent y axes.")
    fig.text(0.5, 0.025, note, ha="center", fontsize=10, color="#49515b")
    fig.tight_layout(rect=(0, 0.09, 1, 0.92))
    for suffix in ["png", "svg"]:
        fig.savefig(HERE / "results" / f"lcop_comparison.{suffix}", dpi=180)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build_parser = sub.add_parser("build", help="Generate inputs from a saved snapshot or original XLSX")
    build_parser.add_argument("--workbook", type=Path)
    build_parser.add_argument("--cny-per-usd", type=float, default=7.2)
    sub.add_parser("run", help="Run combined + standalone configs, verify and plot LCOP")
    args = parser.parse_args()
    if args.command == "build":
        build(args.workbook, args.cny_per_usd)
    else:
        run()
