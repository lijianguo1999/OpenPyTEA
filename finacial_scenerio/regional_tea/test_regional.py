"""Offline integration and independent cash-flow checks against the pilot packages."""
import unittest
from unittest.mock import patch
from .engine import migration, CPI
from tempfile import TemporaryDirectory
from pathlib import Path
import shutil
import numpy as np
from . import DB, CASES, ROOT
from .run import prepare
from .profile import scale
from .engine import catalog, simulate, compare
from .advisor import validate
from economic_uq import EconomicDatabase
from scenario_uq.sampling import Draws, EXPERIMENTS
from paper_uq import read, save


class Regional(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = EconomicDatabase(DB)
        cls.addClassCleanup(cls.db.close)
        cls.jobs = catalog(cls.db, 2024)

    def test_preflight(self):
        for paper in ("D10", "D11", "D13"):
            _, p = prepare(CASES / paper)
            self.assertTrue(p["ready"])
            self.assertTrue(p["notes"])
        with self.assertRaises(ValueError):
            scale("kg", "kWh")

    def test_renamed_and_modified(self):
        with TemporaryDirectory() as temp:
            case = Path(temp) / "new_paper"
            shutil.copytree(CASES / "D09", case)
            _, p = prepare(case)
            self.assertTrue(p["ready"])
            self.assertEqual(p["paper"], "new_paper")
            data = read(case / "parameters.json")
            data["routes"][0]["inputs"][0]["price_unit"] = "kg"
            save(case / "parameters.json", data)
            self.assertFalse(prepare(case)[1]["ready"])

    def test_review_scope(self):
        with TemporaryDirectory() as temp:
            case = Path(temp) / "new_annual"
            shutil.copytree(CASES / "D13", case)
            self.assertEqual(prepare(case)[1]["mode"], "annual")
            data = read(case / "project.json")
            data["plants"][0]["plant"]["variable_opex_inputs"]["H2_cost_year"]["consumption"] = 1
            save(case / "project.json", data)
            self.assertFalse(prepare(case)[1]["ready"])

    def test_mixed_year(self):
        project, profile = prepare(CASES / "D10")
        a, local, _ = simulate(self.db, project, profile, self.jobs["EU-DEU"], 2024, 100, 42)
        p = local["plants"][0]["plant"]
        self.assertEqual(p["plant_products"]["CO2_allowance_kg"]["price"], 0)
        self.assertGreater(p["plant_products"]["oxygen_kg"]["price"], 0)
        self.assertAlmostEqual(p["working_capital"], 4830000 * 1.1301 * 800 / 567.5)
        self.assertAlmostEqual(p["operator_hourly_rate"]["rate"], 20 * 1.1072 * 313.689 / 240.007)
        self.assertLess(a["routes"][0]["costs"]["credit"], 0)

    def test_annual_expenses(self):
        project, profile = prepare(CASES / "D13")
        for region in ("CN-JS", "EU-DEU"):
            a, local, _ = simulate(self.db, project, profile, self.jobs[region], 2024, 100, 42)
            self.assertEqual(len(a["pairs"]), 6)
            v = local["plants"][0]["plant"]["variable_opex_inputs"]
            self.assertAlmostEqual(v["H2_cost_year"]["consumption"], 0.003)
            rows = {row["key"]: row for row in a["routes"][0]["mapping"]}
            self.assertEqual(rows["utilities_cost_year"]["match"], "C")
            if region == "EU-DEU":
                r = rows["H2_cost_year"]["annual_ratio"]
                self.assertAlmostEqual(
                    v["H2_cost_year"]["price"], 12990000 * r["target_usd_kg"] / 5.3
                )
            else:
                self.assertAlmostEqual(
                    v["H2_cost_year"]["price"], 12990000 / 0.951 * 313.689 / 292.655
                )

    def test_screening_markup(self):
        project, profile = prepare(CASES / "D11")
        a, local, arrays = simulate(self.db, project, profile, self.jobs["CN-JS"], 2024, 100, 42)
        self.assertNotIn("pairs", a)
        self.assertNotIn("cheapest", a)
        self.assertEqual(local["plants"][0]["plant"]["loc_factor"], 1)
        self.assertEqual(len(a["routes"]), 7)
        rows = a["routes"][0]["mapping"]
        x = Draws("CN-JS", 2024, 100, 42).sample(rows, EXPERIMENTS["E4"])
        p = local["plants"][0]["plant"]
        annual = (
            sum(v["consumption"] * x[k] for k, v in p["variable_opex_inputs"].items()) * 365 * 0.952
        )
        fc = x["fixed_capital"]
        isbl = fc / 1.82
        # 7% markup on cash cost including the markup itself.
        op = isbl * (0.05 + 0.015 + 0.009 + 1.3 * (0.015 + 0.01))
        residual = Draws("CN-JS", 2024, 100, 42).multiplier(
            next(r for r in rows if r["key"] == "fixed_opex"), {"paper"}
        )
        fixed = (op + 0.07 * (annual + op) / 0.93) * residual
        np.testing.assert_allclose(x["fixed_opex"], fixed, rtol=1e-11)
        disc = 1.1 ** -np.arange(1.0, 21.0)
        ramp = disc @ np.array([0, 0, 0.4, 0.8] + [1] * 16)
        ref = (
            fc * (disc[:3] @ [0.3, 0.6, 0.1] + 0.15 * (disc[2] - disc[-1]))
            + annual * ramp
            + fixed * sum(disc[2:])
        ) / (34748 * ramp)
        np.testing.assert_allclose(ref, arrays["E4__R01"], rtol=1e-10)

    def test_d01_reference(self):
        project, profile = prepare(CASES / "D01")
        self.assertTrue(profile["legacy"])

        # 旧年度库使用 World Bank CPI，并按地区生成论文抽样，仅在回放时恢复。
        class HistoricalDraws(Draws):
            def normal(self, part):
                return super().normal(
                    dict(part, scope=self.region) if part["group"] == "paper" else part
                )

        with patch.dict(CPI, migration.config("migration_rules")["cpi"]), patch(
            __package__ + ".engine.Draws", HistoricalDraws
        ):
            result, _, arrays = simulate(
                self.db, project, profile, self.jobs["CN-JS"], 2024, 100, 42
            )
        self.assertEqual(len(result["pairs"]), 1)
        with np.load(ROOT / "outputs/scenario-uq-annual/D01/2024/samples/CN-JS.npz") as old:
            for k, x in arrays.items():
                np.testing.assert_allclose(x, old[k][:100], atol=1e-9, rtol=0)

    def test_d09_discount(self):
        project, profile = prepare(CASES / "D09")
        r = profile["routes"][0]
        self.assertAlmostEqual(r["base"], 1675.1419288059362)
        self.assertEqual(r["band"], "IE")
        for region, match in [("EU-DEU", "A1"), ("EU-ISL", "A2"), ("CN-YN", "B1")]:
            result, local, arrays = simulate(
                self.db, project, profile, self.jobs[region], 2024, 101, 42
            )
            self.assertNotIn("pairs", result)
            rows = result["routes"][0]["mapping"]
            index = {v["key"]: v for v in rows}
            self.assertEqual(index["electricity_kWh"]["match"], match)
            self.assertEqual(index["unallocated_VCP_EUR"]["match"], "C")
            entry = local["plants"][0]["plant"]
            self.assertEqual(entry["currency"], "USD")
            # D09 pays interest on working capital in fixed costs. No separate draw/release.
            discount = 1.08 ** -np.arange(1.0, 21.0)
            cap = np.dot(discount[:3], [0.3, 0.6, 0.1])
            full = discount[2:].sum()
            ramp = np.dot(discount, [0, 0, 0.3, 0.7] + [1] * 16)
            gen = Draws(region, 2024, 101, 42)
            for exp, groups in EXPERIMENTS.items():
                x = gen.sample(rows, groups)
                var = sum(v["consumption"] * x[k] for k, v in entry["variable_opex_inputs"].items())
                net = (var - 17172 * x["oxygen_kg"]) * 8000 / 24
                expected = (cap * x["fixed_capital"] + full * x["fixed_opex"] + ramp * net) / (
                    12000 * ramp
                )
                np.testing.assert_allclose(arrays[exp + "__R01"], expected, rtol=1e-11)

    def test_ties_and_review(self):
        result = compare(dict(a=np.array([1, 1]), b=np.array([1, 2]), c=np.array([3, 2])))
        self.assertEqual(result["cheapest"], dict(a=0.75, b=0.25, c=0))
        self.assertEqual(len(result["pairs"]), 3)
        with self.assertRaises(ValueError):
            validate([dict(id="a")], {"a": {"price": 1}})
