import json
import unittest
import tempfile
from copy import deepcopy
from pathlib import Path
from zipfile import ZipFile
from io import BytesIO
from app.scenarios.catalog import band, catalog
from app.scenarios.engine import execute, resolve, artifacts, quote_price
from app.scenarios.summary import deterministic_summary
from app.scenarios.service import prepare
from app.routers.scenarios import Batch
from examples.input_configs.case_study_1_cn_regions.run_scenarios import expected_delta

D01 = Path("examples/paper_cases/d01_co_plasma_electrolysis/scenario_test")


def load(p):
    return json.loads(Path(p).read_text())


class Scenarios(unittest.TestCase):
    def test_deterministic_summary(self):
        run = {
            "status": "completed",
            "rows": [
                {
                    "status": "completed", "route": "A",
                    "scenario": {"region": "CN", "year": 2024},
                    "unit": "USD/kg", "gaps": [],
                    "result": {"lcop": 1.0, "capex": 10, "fixed_opex": 2, "variable_opex": 3},
                },
                {
                    "status": "completed", "route": "B",
                    "scenario": {"region": "EU", "year": 2024},
                    "unit": "USD/kg", "gaps": [],
                    "result": {"lcop": 3.0, "capex": 20, "fixed_opex": 4, "variable_opex": 8},
                },
            ],
        }
        summary = deterministic_summary(run)
        self.assertIn("2 / 2", summary["headline"])
        self.assertTrue(summary["key_findings"])
        self.assertTrue(summary["anomalies"])

    def test_workbooks(self):
        meta, prices = catalog()
        self.assertEqual(sum(s["library"] == "CN" for s in meta.values()), 124)
        self.assertEqual(sum(s["library"] == "EU" for s in meta.values()), 204)
        self.assertEqual(
            sum(s["electricity_count"] for s in meta.values() if s["library"] == "CN"), 476
        )
        self.assertEqual(
            len(
                {
                    s["region"]
                    for s in meta.values()
                    if s["library"] == "CN" and s["electricity_count"]
                }
            ),
            15,
        )
        self.assertEqual(
            sum(any(r["item"] == "CO2" for r in prices[s]) for s in meta if s.startswith("EU:")),
            120,
        )

    def test_price(self):
        self.assertEqual(
            [band(e) for e in (19.99, 20, 500, 2000, 20000, 70000, 150000)],
            ["IA", "IB", "IC", "ID", "IE", "IF", "IG"],
        )
        self.assertAlmostEqual(
            quote_price({"unit": "CNY/t", "value": 7200}, "kg", "USD", {"CNY": 1 / 7.2})[0], 1
        )
        self.assertAlmostEqual(
            quote_price({"unit": "EUR/MWh", "value": 90}, "kWh", "USD", {"EUR": 1.1})[0], 0.099
        )
        with self.assertRaises(ValueError):
            quote_price({"unit": "EUR/kWh", "value": 0.1}, "kg", "USD", {"EUR": 1.1})

    def test_d01(self):
        base = load(D01 / "base.json")
        source = deepcopy(base)
        profile = load(D01 / "settings.json")
        _, rows, _ = prepare(Batch(project=base, **profile).model_dump(exclude_none=True), None)
        execute(base, rows)
        self.assertEqual(len(rows), 6)
        self.assertTrue(all(r["status"] == "completed" for r in rows))
        self.assertEqual(base, source)
        self.assertEqual(rows[2]["decisions"][-1]["band"], "IG")
        self.assertAlmostEqual(rows[0]["result"]["lcop"], 1.069885245, places=7)
        with ZipFile(BytesIO(artifacts(base, rows))) as z:
            self.assertEqual(len([s for s in z.namelist() if s.endswith("project.json")]), 3)
            self.assertIn("comparison.svg", z.namelist())
        del profile["scenarios"][0]["quotes"]
        _, rows, _ = prepare(Batch(project=base, **profile).model_dump(exclude_none=True), None)
        self.assertTrue(rows[0]["gaps"])
        rows[2]["entry"]["equipment"] = [{}]
        execute(base, rows)
        self.assertEqual(
            [r["status"] for r in rows], ["blocked", "blocked", "failed"] + ["completed"] * 3
        )

    def test_reference_mismatch_is_review_only(self):
        base = load(D01 / "base.json")
        profile = load(D01 / "settings.json")
        del base["plants"][0]["plant"]["fixed_opex_components"]["supervision_costs"]
        base["plants"][1]["plant"]["variable_opex_inputs"]["conversion_electricity"][
            "consumption"
        ] -= 1000
        _, rows, _ = prepare(Batch(project=base, **profile).model_dump(exclude_none=True), None)
        execute(base, rows[:2])
        for r, key in zip(rows, ["fixed_opex", "conversion_electricity"]):
            self.assertEqual(r["status"], "completed")
            self.assertTrue(r["reference_review"])
            expected_metric = key if key in ("fixed_opex", "capex", "annual_production") else "base cost " + key
            self.assertIn(expected_metric, {c["metric"] for c in r["reference_checks"]})
            self.assertIn("result", r)
        with ZipFile(BytesIO(artifacts(base, rows[:2]))) as z:
            self.assertTrue(any(n.endswith("project.json") for n in z.namelist()))

    def test_case_study_and_zero_override(self):
        base = load("examples/input_configs/case_study_1/project.json")
        details = {
            "0": dict(
                currency="USD", product_unit="kg", units={"electricity": "kWh", "water": "kg"}
            )
        }
        rows = resolve(
            base,
            [0],
            [
                dict(
                    scenario=dict(id=str(i), year=2024, library="Custom", region="Contract"),
                    prices=[],
                    retain_base=True,
                    overrides={"electricity": {"unit": "USD/kWh", "value": i}},
                )
                for i in (0.05, 0.06, 0)
            ],
            details,
            {},
        )
        execute(base, rows)
        self.assertTrue(all(r["status"] == "completed" for r in rows), rows[0]["gaps"])
        for i, delta in enumerate((0.01, -0.05), 1):
            self.assertAlmostEqual(
                rows[i]["result"]["lcop"] - rows[0]["result"]["lcop"],
                expected_delta(base["plants"][0]["plant"], delta),
                places=7,
            )

    def test_brex_proxy_estimates(self):
        from app.scenarios.estimates import brex_estimate, baseline, setup_estimated_project

        template = load("examples/input_configs/case_study_1/project.json")
        plants = []
        for name in ("湿法冶金路线族占位", "直接火法冶金路线族占位", "预处理后火法冶金路线族占位"):
            entry = deepcopy(template["plants"][0])
            entry["name"] = entry["plant"]["plant_name"] = name
            entry["equipment"] = []
            entry["plant"].update(
                process_type=None,
                country=None,
                region=None,
                currency="USD",
                interest_rate=0.1,
                project_lifetime=10,
                plant_utilization=300 / 365,
                tax_rate=None,
                operator_hourly_rate={"rate": None},
                operators_hired=None,
                plant_products={},
                variable_opex_inputs={"battery packs": {"consumption": 10000 / 300, "price": None}},
            )
            entry["plant"].pop("fixed_opex_components", None)
            entry["plant"].pop("fixed_capital_components", None)
            plants.append(entry)
        base = deepcopy(template)
        base["project"] = {"name": "BREX", "description": "Test"}
        base["active_plant"] = 0
        base["plants"] = plants
        details = {}
        notes = {}
        for i, entry in enumerate(plants):
            notes[i] = brex_estimate(entry, details.setdefault(str(i), {}))
        self.assertEqual(len(notes), 3)
        self.assertTrue(all(notes.values()))
        self.assertEqual(set(plants[0]["plant"]["plant_products"]), {"battery packs processed"})
        self.assertIn("gas", plants[1]["plant"]["variable_opex_inputs"])
        self.assertIn("50%", " ".join(notes[0]))
        setup_estimated_project(base)
        rows = baseline(base, details)
        self.assertEqual(len(rows), 3)
        self.assertTrue(
            all(row["status"] == "completed" and row["result"]["lcop"] > 0 for row in rows), rows
        )

    def test_brex_blocks(self):
        base = load("examples/input_configs/case_brex/workbench_no_search/project.json")
        _, rows, _ = prepare(
            Batch(project=base, indices=[0, 1, 2], scenarios=[{"id": "EU:DEU_2024"}]).model_dump(
                exclude_none=True
            ),
            None,
        )
        execute(base, rows)
        for row in rows:
            self.assertEqual(row["status"], "blocked")
            self.assertNotIn("result", row)
            self.assertIn("Equipment or usable capital basis", row["gaps"])
