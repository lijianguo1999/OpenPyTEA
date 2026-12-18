"""Offline regression for dated prices, native overrides and product bases."""
from copy import deepcopy
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import numpy as np

from . import DB, CASES
from .analysis import attribution, costs
from .engine import Draws, EXPERIMENTS, catalog, factors, plant, simulate
from .normalization import CPI, CEPCI, FX, year_noise, year_record
from .profile import check_raw, load, economics
from economic_uq import EconomicDatabase
from paper_uq import read, save


os.environ.setdefault("OPENPYTEA_DISABLE_API_MAPPING", "1")


class Normalization(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = EconomicDatabase(DB)
        cls.addClassCleanup(cls.db.close)
        cls.jobs = catalog(cls.db, 2024)

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.case = Path(temp.name) / "unit_case"
        for key in ("project", "parameters", "comparison", "provenance", "validation"):
            save(self.case / (key + ".json"), read(CASES / "D09" / (key + ".json")))

    def simulate(self, project, profile):
        self.assertTrue(profile["ready"], profile["errors"])
        output, local, arrays = simulate(
            self.db, project, profile, self.jobs["CN-JS"], 2024, 100, 42
        )
        result = output["routes"][0]
        entry = local["plants"][0]
        route = profile["routes"][0]
        breakdown = costs.breakdown(entry, route, result)[0]
        rows = result["mapping"]
        replay = attribution.calculate(
            entry, rows, breakdown, Draws("CN-JS", 2024, 100, 42), arrays["E4__R01"]
        )
        self.assertLess(replay["attribution"]["replay_error"], 1e-6)
        return entry, {r["key"]: r for r in rows}, arrays

    def test_series_and_proxy_window(self):
        self.assertEqual(set(CPI), set(range(2005, 2025)))
        self.assertEqual(
            [FX["EUR", y] for y in range(2005, 2010)], [1.2449, 1.2563, 1.3711, 1.4726, 1.3935]
        )
        self.assertEqual(CPI[2005], 195.292)
        self.assertEqual(factors(dict(year=2020, currency="USD"), 2024)["cpi"], 313.689 / 258.811)
        self.assertEqual(year_noise(2005, "CPI")["years"], [2005, 2006, 2007])
        self.assertAlmostEqual(
            year_noise(2020, "CEPCI")["sigma"],
            np.std([np.log(CEPCI[2020] / CEPCI[y]) for y in range(2018, 2023)]),
        )
        errors = []
        for y in (None, 2005, 2026):
            self.assertIsNone(year_record(0, dict(year=y), "成本基年", errors.append)["effective_year"])
        self.assertEqual(len(errors), 3)
        self.assertIn("发表年份", errors[0])
        self.assertIn("2004", errors[1])
        self.assertIn("2025", errors[2])

    def test_missing_or_temporary_base(self):
        path = self.case / "parameters.json"
        data = read(path)
        r = data["routes"][0]
        r.pop("cost_year")
        save(path, data)
        self.assertFalse(load(self.case)[1]["ready"])
        data["publication_year"] = 2021
        for year in (0, None, 2021):
            r.update(cost_year=year, conversion_basis="2021仅作为发表年份记录")
            save(path, data)
            _, profile = load(self.case)
            self.assertTrue(profile["ready"], profile["errors"])
            route = profile["routes"][0]
            self.assertEqual(route["year"], 2020)
            self.assertEqual(route["reported_year"], year)
            self.assertEqual(route["year_info"]["equipment"][0]["effective_year"], 2014)
            self.assertTrue(route["year_info"]["base"]["requires_review"])

    def test_capital_only_not_inherited_by_operating_prices(self):
        path = self.case / "parameters.json"
        data = read(path)
        data["publication_year"] = 2021
        route = data["routes"][0]
        route.update(
            conversion_basis="设备成本更新至2014年，运行报价来自不同年份，未统一平减。", price_years={"oxygen_kg": 2012}
        )
        save(path, data)
        _, profile = load(self.case)
        self.assertTrue(profile["ready"], profile["errors"])
        r = profile["routes"][0]
        self.assertEqual((r["year"], r["operating_year"]), (2014, 2020))
        self.assertEqual(r["year_info"]["prices"]["oxygen_kg"]["effective_year"], 2012)
        route.update(cost_year_scope="uniform")
        save(path, data)
        self.assertEqual(load(self.case)[1]["routes"][0]["operating_year"], 2014)

    def test_equipment_and_price_years(self):
        path = self.case / "parameters.json"
        data = read(path)
        data["publication_year"] = 2021
        data["routes"][0]["price_years"] = dict(oxygen_kg=2005, operator_hourly_rate=0)
        for item in data["routes"][0]["inputs"]:
            item["price_year"] = None
        save(path, data)
        path = self.case / "project.json"
        data = read(path)
        eq = data["plants"][0]["equipment"][0]
        eq["purchased_cost"] /= 2
        eq.pop("cost_year")
        data["plants"][0]["equipment"].append(
            dict(eq, name="historic", cost_year=2005, target_year=2005)
        )
        save(path, data)
        project, profile = load(self.case)
        local, rows, _ = self.simulate(project, profile)
        self.assertEqual([e["cost_year"] for e in local["equipment"]], [2020, 2005])
        self.assertNotIn("cost_year", read(path)["plants"][0]["equipment"][0])
        native = plant(local)
        native.calculate_levelized_cost()
        self.assertAlmostEqual(
            native.isbl, sum(3350000 * FX["EUR", y] * CEPCI[2024] / CEPCI[y] for y in (2020, 2005))
        )
        self.assertAlmostEqual(
            rows["oxygen_kg"]["value"], 0.0542 * FX["EUR", 2005] * CPI[2024] / CPI[2005]
        )
        self.assertAlmostEqual(
            local["plant"]["operator_hourly_rate"]["rate"],
            37.5 * FX["EUR", 2020] * CPI[2024] / CPI[2020],
        )

        def noises(key):
            return [z for z in rows[key]["parts"] if z["id"].startswith("base-year/")]

        self.assertEqual(noises("electricity_kWh"), [])
        self.assertEqual(noises("oxygen_kg"), [])
        a, b = noises("fixed_capital")[0], noises("fixed_opex")[0]
        self.assertTrue(0 < a["share"] < 1)
        self.assertEqual((a["index"], b["index"]), ("CEPCI", "CPI"))
        np.testing.assert_equal(
            Draws("CN-JS", 2024, 100, 42).normal(a), Draws("EU-DEU", 2024, 100, 42).normal(b)
        )

    def test_mixed_fees_native_response(self):
        for mode in ("default", "mixed", "zero"):
            project, profile = load(self.case)
            p = project["plants"][0]["plant"]
            p.pop("fixed_opex_factors")
            p["fp"] = 1.15
            if mode == "mixed":
                p["fixed_opex_components"].update(patents_royalties=0, RnD_costs=4000)
                p["fixed_opex_factors"] = dict(distribution_selling=0.045)
            elif mode == "zero":
                p["fixed_opex_components"].update(
                    patents_royalties=0, RnD_costs=0, distribution_selling_costs=0
                )
            local, rows, _ = self.simulate(project, profile)
            self.assertEqual(rows["fixed_opex"]["dynamic_markup"], mode != "zero")
            x = Draws("CN-JS", 2024, 100, 42).sample(list(rows.values()), EXPERIMENTS["E1"])
            for i in range(3):
                native = plant(local)
                for k, v in native.variable_opex_inputs.items():
                    v["price"] = x[k][i]
                self.assertAlmostEqual(native.calculate_fixed_opex(), x["fixed_opex"][i], places=6)

    def test_tonne_product(self):
        original, profile = load(self.case)
        _, _, kg = self.simulate(original, profile)
        data = deepcopy(original)
        plant_data = data["plants"][0]["plant"]
        main, side = plant_data["plant_products"].values()
        plant_data["plant_products"] = {
            "FA85_MeOH_t": dict(main, production=36, price=650),
            "oxygen_kg": side,
        }
        save(self.case / "project.json", data)
        validation = read(self.case / "validation.json")
        trial = validation["base_trials"][0]
        trial.update(product="FA85_MeOH_t", annual_output_unit="kg/year", lcop=trial["lcop"] * 1000)
        save(self.case / "validation.json", validation)
        project, profile = load(self.case)
        _, _, tonnes = self.simulate(project, profile)
        self.assertAlmostEqual(profile["routes"][0]["annual_t"], 12000)
        for key in kg:
            np.testing.assert_allclose(tonnes[key], kg[key], rtol=1e-10)

    def test_power_and_specific_energy_reproduce_same_regional_samples(self):
        path = self.case / "parameters.json"
        data = read(path)
        power = next(v for v in data["routes"][0]["inputs"] if v["key"] == "electricity_kWh")
        _, _, original = self.simulate(*load(self.case))
        for spec in (
            dict(quantity=4.054, quantity_unit="MWh/t", basis="t_product"),
            dict(quantity=6.081, quantity_unit="MW", basis="rate", hours_per_operating_day=24),
        ):
            power.update(spec)
            save(path, data)
            project, profile = load(self.case)
            _, _, converted = self.simulate(project, profile)
            route = profile["routes"][0]
            self.assertAlmostEqual(route["power_mwh"], 48648)
            item = next(x for x in route["items"] if x["key"] == "electricity_kWh")
            audit = item["evidence"]["unit_conversion"]
            self.assertEqual(audit["provider"], "pint")
            self.assertAlmostEqual(audit["daily_cost"], 4.054 * 36 * 95.09)
            for key in original:
                np.testing.assert_allclose(converted[key], original[key], rtol=1e-10)

    def test_source_daily_needs_exact_quantity(self):
        raw = dict(quantity=1.66, quantity_unit="t", basis="t_product", price=23.7, price_unit="t")
        v = dict(consumption=166000, price=0.0237)
        source = check_raw(raw, v, "kg", 100000, 347.48)
        with self.assertRaisesRegex(ValueError, "166000"):
            check_raw(raw, dict(v, consumption=166), "kg", 100000, 347.48)
        for amount, expected in [(166, True), (165, False)]:
            prov = {
                "inputs": dict(
                    path="inputs", type="derived", value={"CO2_kg": dict(consumption=amount)}
                )
            }
            errors = []
            result = economics.evidence(prov, "inputs.CO2_kg", v, errors.append, raw, source)
            self.assertEqual(not errors, expected)
            self.assertEqual("source_daily_conversions" in result, expected)
