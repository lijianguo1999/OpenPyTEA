"""Offline check of the native OpenPyTEA price configuration for two scenarios."""
from pathlib import Path
import csv, json, math
import numpy as np
from openpytea.io import _build_equipment_list, _build_plant
from openpytea.analysis import monte_carlo
from economic_uq import EconomicDatabase, OpenPyTEAAdapter

HOME = Path(__file__).resolve().parents[1]
DATA = HOME.parents[1] / "examples/paper_cases/d01_co_plasma_electrolysis/scenario_test/results"


def validate():
    with (DATA / "comparison.csv").open(encoding="utf-8-sig") as f:
        references = list(csv.DictReader(f))
    result = []
    with EconomicDatabase(HOME / "database/economic_scenarios.sqlite") as db:
        adapter = OpenPyTEAAdapter(db)
        for n, (region, item) in enumerate(
            [
                ("CN-JS", "carbon_dioxide_liquid"),
                ("EU-DEU", "carbon_dioxide"),
            ],
            1,
        ):
            project = json.loads((DATA / f"scenario_{n}/project.json").read_text())
            price = db.get_price(region, 2024, item)
            for entry in project["plants"]:
                plant = entry["plant"]
                ref = next(
                    float(row["lcop"])
                    for row in references
                    if row["route"] == entry["name"] and row["library"] == region[:2]
                )
                feed = plant["variable_opex_inputs"]["CO₂_feed"]
                plant["project_uncertainties"] = {
                    k: dict(dist_id=1, std=0)
                    for k in [
                        "fixed_capital_factor",
                        "fixed_opex_factor",
                        "interest_rate",
                        "project_lifetime",
                    ]
                }
                plant["operator_hourly_rate"].update(dist_id=1, std=0)
                for uq in (False, True):
                    conf, audit = adapter.convert(
                        price,
                        currency="USD",
                        unit="kg",
                        fx={"CNY": 1 / 7.2},
                        enable_uncertainty=uq,
                    )
                    np.testing.assert_allclose(
                        feed["price"],
                        conf["price"],
                        rtol=1e-10,
                    )
                    feed.update(conf)
                    obj = _build_plant(entry, _build_equipment_list(entry))
                    mc = monte_carlo(
                        obj,
                        num_samples=20000 if uq else 100,
                        batch_size=2000,
                        random_seed=42,
                    )
                    y = mc["metrics"]["LCOP"]
                    if not uq:
                        np.testing.assert_allclose(y, ref, rtol=1e-10)
                        continue
                    (draws,) = [v for v in mc["inputs"].values() if np.ptp(v) > 0]
                    slope = feed["consumption"] / plant["plant_products"]["CO"]["production"]
                    np.testing.assert_allclose(
                        y,
                        ref + slope * (draws - feed["price"]),
                        rtol=1e-10,
                    )
                    u = price.uncertainty
                    np.testing.assert_allclose(
                        np.log(draws).std(),
                        u["log_sigma"],
                        rtol=0.03,
                    )
                    np.testing.assert_allclose(
                        np.log(draws).mean(),
                        conf["price_uncertainty"]["loc"],
                        atol=0.03 * u["log_sigma"],
                    )
                    result.append(
                        dict(
                            region=region,
                            route=entry["name"],
                            base=1000 * ref,
                            quantiles=list(np.percentile(y * 1000, [5, 50, 95])),
                            config=conf,
                            audit=audit,
                        )
                    )
    reports = HOME / "reports"
    (reports / "d01.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    md = [
        "# D01 单输入分布验证",
        "",
        "单位为 USD/t CO，2024 年价格情景，沿用案例投资与费用条件。江苏使用 7.2 CNY/USD 假设汇率，德国使用库内年汇率。两个情景均沿用 D01 的 CO₂ 代理约定。仅 CO₂ 单价按本库先验抽样，其他参数固定。每组 20,000 次，种子 42。",
        "",
        "| 地区 | 路线 | 固定值 | P5 | P50 | P95 |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for row in result:
        md.append(
            f"| {row['region']} | {row['route']} | "
            + " | ".join(f"{v:.3f}" for v in [row["base"], *row["quantiles"]])
            + " |"
        )
    md += [
        "",
        "固定值与仓库原始 comparison.csv 逐组一致。所有随机样本用 D01 平坦现金流下的单位产品用量乘单价差独立核对。该验证只说明分布传递和价格单位换算正确，无法证明价格先验区间的市场覆盖率。",
    ]
    (reports / "d01.md").write_text("\n".join(md) + "\n")


if __name__ == "__main__":
    validate()
