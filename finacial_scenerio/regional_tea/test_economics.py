"""Acceptance and negative tests for standardized paper inputs."""
import unittest
import tempfile
import os
import math
from pathlib import Path
from unittest.mock import patch
import numpy as np
from . import DB
from .benchmark import evaluate_route, metadata_control
from .engine import catalog, localize, cashflow, plant, simulate
from scenario_uq.sampling import Draws, EXPERIMENTS
from .profile import case_paths, FILES, mapping_snapshot
from .analysis import attribution, costs
from .run import prepare
from .economics import economic_profile
from . import economics as economic_rules
from . import auto_mapping
from economic_uq import EconomicDatabase
from economic_uq.query import Price
from paper_uq import read, save
from scenario_uq import migration

# Unit tests stay deterministic and do not send paper content to an API.
os.environ.setdefault("OPENPYTEA_DISABLE_API_MAPPING", "1")


class Economics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = EconomicDatabase(DB)
        cls.addClassCleanup(cls.db.close)
        cls.jobs = catalog(cls.db, 2024)
        cls.cases = case_paths()

    def test_baselines(self):
        count = 0
        for name in ("D02-", "D04", "D06", "D12", "D18"):
            case = self.cases[name]
            p, f = prepare(case)
            self.assertTrue(f["ready"], f["errors"])
            self.assertIsNone(f["mode"])
            self.assertFalse(f["legacy"])
            self.assertEqual(f["grade"], "B" if name in {"D04", "D12"} else "C")
            for args in zip(
                p["plants"], f["routes"], read(case / "validation.json")["base_trials"], strict=True
            ):
                probe = evaluate_route(*args)
                self.assertTrue(probe["scalar_ok"] and probe["vector_ok"], probe)
                count += 1
        self.assertEqual(count, 13)

    def test_separate_price_evidence(self):
        case = self.cases["D10"]
        _, profile = prepare(case)
        item = next(v for v in profile["routes"][0]["items"] if v["key"] == "oxygen_kg")
        fields = {
            v["path"].split(".")[-1]: v["basis"]
            for v in read(case / "provenance.json")
            if "oxygen_kg." in v["path"]
        }
        self.assertEqual(item["source"], fields["price"])
        self.assertIn(fields["production"], item["evidence"]["basis"])

    def test_metadata(self):
        self.assertIs(prepare(self.cases["D01"])[1]["comparable"], True)
        for name, path in self.cases.items():
            if name.startswith("paper-"):
                continue
            probe = metadata_control(path)
            self.assertTrue(probe["same_base"] and probe["description_change"], name)

    def test_auto_mapping_validation_restricts_api_to_database_catalog(self):
        catalog = self.db.db.execute(
            "SELECT c.commodity_id,c.name,group_concat(DISTINCT p.unit) "
            "FROM commodities c LEFT JOIN prices p USING(commodity_id) "
            "WHERE c.commodity_id='natural_gas' GROUP BY c.commodity_id,c.name"
        ).fetchone()
        units = catalog[2].split(",")
        entry = {"catalog": [catalog[0]], "units_by_commodity": {catalog[0]: units}}
        matched = {
            "commodity_id": "natural_gas",
            "confidence": 0.99,
            "reason": "名称及用途匹配",
            "conversion_proxy": {
                "source_unit": "kg",
                "target_unit": "MWh",
                "factor": 0.0139,
                "relative_uncertainty": 0.2,
                "source": "API 工程代理，典型低位热值",
            },
        }
        result = auto_mapping._validate(matched, entry, "MWh")
        self.assertEqual(result["commodity_id"], "natural_gas")
        self.assertAlmostEqual(result["conversion_proxy"]["factor"], 0.0139)
        with self.assertRaises(ValueError):
            auto_mapping._validate({**matched, "commodity_id": "made_up"}, entry, "MWh")
        electricity_entry = {
            "catalog": ["electricity", "natural_gas"],
            "units_by_commodity": {"electricity": ["kWh"], "natural_gas": units},
        }
        electricity = {
            "commodity_id": "electricity",
            "confidence": 0.98,
            "reason": "论文证据明确说明为购电",
            "conversion_proxy": None,
        }
        self.assertEqual(
            auto_mapping._validate(electricity, electricity_entry, "MWh", "electricity")[
                "commodity_id"
            ],
            "electricity",
        )
        with self.assertRaisesRegex(ValueError, "必须匹配指定商品"):
            auto_mapping._validate(matched, electricity_entry, "MWh", "electricity")
        direct_units = {"catalog": ["natural_gas"], "units_by_commodity": {"natural_gas": ["kWh"]}}
        direct = {
            **matched,
            "conversion_proxy": {
                "source_unit": "kWh",
                "target_unit": "MWh",
                "factor": 0.001,
                "relative_uncertainty": 0,
                "source": "exact SI conversion",
            },
        }
        self.assertIsNone(auto_mapping._validate(direct, direct_units, "MWh")["conversion_proxy"])

    def test_common_chinese_energy_names_use_deterministic_database_aliases(self):
        for key, expected in (
            ("净购电_MWh", "electricity"),
            ("购电_MWh", "electricity"),
            ("天然气_MWh", "natural_gas"),
        ):
            with self.subTest(key=key):
                kind, unit, commodity, _ = economic_rules.classify(
                    key,
                    "variable_opex_inputs",
                    {"consumption": 1.0, "price": 1.0},
                    "USD",
                    {"basis": "论文明确给出的能源用途及热量"},
                    economic_rules.commodities(),
                    lambda message: self.fail(message),
                )
                self.assertEqual((kind, unit, commodity), ("input", "MWh", expected))

    def test_unmapped_heat_and_unknown_energy_fall_back_without_becoming_electricity(self):
        for key, basis, expected in (
            (
                "steam_unspecified_grade_kWh",
                "表13披露总供热需求，表8披露蒸汽供热价格",
                "thermal_energy",
            ),
            ("process_energy_kWh", "论文只报告综合能源费用，载能形式不详", "unmapped_energy"),
        ):
            stopped = []
            result = economic_rules.classify(
                key,
                "variable_opex_inputs",
                {"consumption": 1.0, "price": 0.012},
                "EUR",
                {"basis": basis},
                economic_rules.commodities(),
                stopped.append,
            )
            self.assertEqual(result, ("input", "kWh", None, expected))
            self.assertEqual(stopped, [])

    def test_electricity_intent_is_explicit_and_excludes_heat(self):
        self.assertTrue(economic_rules.electricity_intent("purchased_electricity_MWh"))
        self.assertTrue(economic_rules.electricity_intent("净购电_MWh"))
        self.assertFalse(
            economic_rules.electricity_intent("steam_unspecified_grade_kWh", "蒸汽由厂区供热系统提供")
        )

    def test_paper_uncertainty_is_paired_across_regions(self):
        cn = Draws("CN-JS", 2024, 100, 42)
        eu = Draws("EU-DEU", 2024, 100, 42)
        paper_part = {"group": "paper", "id": "R01/steam", "sigma": 0.2}
        database_part = {"group": "db", "id": "electricity/CN-JS", "sigma": 0.2}
        np.testing.assert_array_equal(cn.normal(paper_part), eu.normal(paper_part))
        self.assertFalse(np.array_equal(cn.normal(database_part), eu.normal(database_part)))

    def test_api_mapping_can_require_electricity(self):
        catalog = [{"id": "electricity", "name": "电力", "units": ["kWh"]}]
        response = {
            "commodity_id": "electricity",
            "confidence": 0.97,
            "reason": "论文名称明确为外购电力",
            "conversion_proxy": None,
        }
        with tempfile.TemporaryDirectory() as temp:
            with (
                patch.object(auto_mapping, "HOME", Path(temp)),
                patch.object(auto_mapping, "_settings", return_value=("key", "model", 1)),
                patch.object(auto_mapping, "_api_result", return_value=response) as api,
                patch.dict(os.environ, {"OPENPYTEA_DISABLE_API_MAPPING": "0"}),
            ):
                result = auto_mapping.recommend(
                    "purchased_electricity_MWh",
                    "MWh",
                    "论文明确按购电量和电价计费",
                    catalog,
                    required_commodity="electricity",
                )
        self.assertEqual(result["commodity_id"], "electricity")
        self.assertIn("必须严格返回 electricity", api.call_args.args[0])

    def test_mapping_cache_is_scoped_by_paper_basis(self):
        catalog = [{"id": "electricity", "name": "电力", "units": ["kWh"]}]
        response = {
            "commodity_id": "electricity",
            "confidence": 0.95,
            "reason": "输入明确为购电",
            "conversion_proxy": None,
        }
        with tempfile.TemporaryDirectory() as temp:
            with (
                patch.object(auto_mapping, "HOME", Path(temp)),
                patch.object(auto_mapping, "_settings", return_value=("key", "model", 1)),
                patch.object(auto_mapping, "_api_result", return_value=response) as api,
                patch.dict(
                    os.environ,
                    {
                        "OPENPYTEA_DISABLE_API_MAPPING": "0",
                        "AICODEMIRROR_MAPPING_MODEL": "model-a",
                    },
                ),
            ):
                first = auto_mapping.recommend("energy", "MWh", "购电", catalog)
                repeated = auto_mapping.recommend("energy", "MWh", "购电", catalog)
                other_basis = auto_mapping.recommend("energy", "MWh", "外送电", catalog)
                with patch.dict(os.environ, {"AICODEMIRROR_MAPPING_MODEL": "model-b"}):
                    other_model = auto_mapping.recommend("energy", "MWh", "购电", catalog)
        self.assertEqual(first, repeated)
        self.assertEqual(api.call_count, 3)
        self.assertEqual(other_basis["commodity_id"], "electricity")
        self.assertEqual(other_model["commodity_id"], "electricity")

    def test_previously_supported_cases_still_pass_profile_preflight(self):
        for name in ("D01", "D09", "D11", "D12", "D13"):
            with self.subTest(paper=name):
                _, profile = prepare(self.cases[name])
                self.assertTrue(profile["ready"], profile["errors"])
                if name == "D12":
                    self.assertTrue(
                        any("未分级供热" in note for note in profile["notes"]),
                        profile["notes"],
                    )

    def test_conflicts_and_invalid_units(self):
        with tempfile.TemporaryDirectory() as temp:
            src = self.cases["D04"]
            dst = Path(temp) / "unseen"
            for k in (*FILES, "validation"):
                save(dst / (k + ".json"), read(src / (k + ".json")))
            q = dst / "provenance.json"
            prov = read(q)
            next(r for r in prov if r["path"].endswith("CO2_kg.price"))["value"] = 12
            save(q, prov)
            self.assertFalse(prepare(dst)[1]["ready"])
            save(q, read(src / q.name))
            proj = read(dst / "project.json")
            proj["plants"][0]["plant"]["plant_products"] = {}
            save(dst / "project.json", proj)
            with self.assertRaises(ValueError):
                prepare(dst)

    def test_reported_basis_values_are_checked_after_input_unit_conversion(self):
        path = "plants[0].plant.variable_opex_inputs.co2_kg"
        provenance = economic_rules.provenance_index(
            [
                {
                    "path": path,
                    "type": "reported",
                    "value": {"quantity": 834, "price": 38.4},
                    "basis": "834 kg/t-product and 38.4 EUR/t converted to kg/day and EUR/kg",
                }
            ]
        )
        engine_input = {"consumption": 30024, "price": 0.0384}

        def reject(message):
            raise ValueError(message)

        with self.assertRaisesRegex(ValueError, "系谱与项目矛盾"):
            economic_rules.evidence(provenance, path, engine_input, reject)
        evidence = economic_rules.evidence(
            provenance,
            path,
            engine_input,
            reject,
            source_values={"quantity": 834, "price": 38.4},
        )
        self.assertEqual(evidence["status"], "numeric")
        self.assertEqual(evidence["numeric"], ["price"])

    def test_unallocated_currency_per_day_is_a_daily_residual(self):
        stopped = []
        result = economic_rules.classify(
            "unallocated_vcp_EUR_per_day",
            "variable_opex_inputs",
            {"consumption": 1410.79944, "price": 1},
            "EUR",
            {"basis": "Residual annual VCP divided by operating days"},
            {},
            stopped.append,
        )
        self.assertEqual(result, ("residual", "运行日", None, "daily_amount"))
        self.assertEqual(stopped, [])

    def materialize(self, name, reg="EU-DEU", i=0):
        p, f = prepare(self.cases[name])
        e, rows = localize(self.db, p["plants"][i], f["routes"][i], self.jobs[reg], 2024, False)
        return e, {r["key"]: r for r in rows}

    def test_nonunit_capital(self):
        e, rows = self.materialize("D04")
        self.assertGreater(rows["CO2_kg"]["value"], 0)
        self.assertEqual(rows["H2_kg"]["commodity"], "hydrogen")
        np.testing.assert_allclose(
            rows["fixed_capital"]["value"], 2e8 * 1.3297 * 800 / 576.1, rtol=1e-12
        )
        draws = {k: np.full(3, r["value"], dtype=float) for k, r in rows.items()}
        f = np.array([0.8, 1, 1.2])
        draws["fixed_capital"] *= f
        y = cashflow(e, list(rows.values()), draws)
        refs = []
        for scale in f:
            obj = plant(e)
            obj.working_capital *= scale
            obj.calculate_fixed_capital(fc=obj.fc * scale)
            current = obj.calculate_fixed_opex(fp=1.0)
            obj.calculate_fixed_opex(fp=rows["fixed_opex"]["value"] / current)
            refs.append(1000 * obj.calculate_levelized_cost())
        np.testing.assert_allclose(y, refs, rtol=1e-10)

    def test_extra_investment(self):
        entry, rows = self.materialize("D06")
        draws = {k: np.full(2, r["value"], dtype=float) for k, r in rows.items()}
        key = next(k for k in rows if k.startswith("additional_capex/"))
        draws[key][1] += 1e6
        y = cashflow(entry, list(rows.values()), draws)
        model = plant(entry)
        self.assertAlmostEqual(y[0], 1000 * model.calculate_levelized_cost())
        prod = model._discounted_totals()[-1][0]
        self.assertAlmostEqual(
            y[1] - y[0], 1e9 / prod / (1 + model.interest_rate) ** rows[key]["period"]
        )
        self.assertEqual(rows["liquid_oxygen_kg"]["category"], "credit")

    def test_api_unit_conversion_proxy_converts_price_and_adds_uncertainty(self):
        class Database:
            config = {"distribution_rules": {"log_tail_sigma": 3}}

            def get_scenario(self, *args):
                return [
                    Price(
                        "gas-price",
                        2.0,
                        "USD",
                        "kg",
                        {
                            "baseline_statistic": "mean",
                            "distribution": "lognormal",
                            "calibration_status": "calibrated",
                            "log_mu": math.log(2.0),
                            "log_sigma": 0.1,
                            "std": 0.1,
                        },
                        {
                            "variant": "",
                            "cell": "A1",
                            "sheet": "gas",
                            "unknown": "",
                            "reason": "database quote",
                            "workbook": "gas.xlsx",
                            "year": 2024,
                            "usd_per_eur": None,
                            **dict.fromkeys("RCTGSB", 1),
                        },
                        [{"shared_factor_id": "database/gas", "component": "T", "log_sigma": 0.1}],
                    )
                ]

        paper = {
            "key": "natural_gas_MWh",
            "route": "R01",
            "id": "R01/natural_gas_MWh",
            "value": 0.5,
            "unit": "USD/MWh",
            "target_unit": "MWh",
            "kind": "input",
            "source": "paper",
            "matrix": "PM-05",
            "scores": {"R": 2, "C": 2, "S": 2, "B": 3},
            "log_components": {"R": 0.1, "C": 0.1, "S": 0.1, "B": 0.1},
            "unit_conversion_proxy": {
                "source_unit": "kg",
                "target_unit": "MWh",
                "factor": 0.0139,
                "relative_uncertainty": 0.1,
                "source": "documented gas heating value",
            },
        }
        result = migration.resolve(
            Database(),
            paper,
            "CN-JS",
            2024,
            {"commodities": {"natural_gas_MWh": "natural_gas"}, "proxies": {}, "tariff": "IA"},
            {
                "year": 2024,
                "cepci": 1,
                "cpi": 1,
                "usd_per_source": 1,
                "operating_year": 2024,
                "operating_fx": 1,
                "location": 1,
                "base": 2024,
            },
        )
        self.assertAlmostEqual(result["value"], 2.0 / 0.0139)
        self.assertEqual(result["audit"]["target_unit"], "USD/MWh")
        conversion = next(v for v in result["parts"] if v.get("kind") == "conversion_proxy")
        self.assertEqual(conversion["group"], "transfer")
        self.assertAlmostEqual(result["audit"]["unit_factor"], 1 / 0.0139)
        draws = Draws("CN-JS", 2024, 1000, 42)

        def multiplier(exp):
            return draws.multiplier(result, EXPERIMENTS[exp])

        np.testing.assert_array_equal(multiplier("E0"), np.ones(1000))
        np.testing.assert_array_equal(multiplier("E2"), np.ones(1000))
        self.assertGreater(multiplier("E3").std(), 0.08)
        np.testing.assert_allclose(multiplier("E4"), multiplier("E1") * multiplier("E3"))
        np.testing.assert_array_equal(
            multiplier("E3"), Draws("EU-DEU", 2024, 1000, 42).multiplier(result, EXPERIMENTS["E3"])
        )
        self.assertAlmostEqual(conversion["sigma"], math.sqrt(math.log1p(0.1**2)))

    def test_frozen_gas_proxy_affects_only_cross_dimension_lcop(self):
        # D05 天然气按 kWh 使用。江苏按 kg 报价，德国直接按 kWh 报价。
        key = "natural_gas_DACC_kWh"
        proxy = dict(
            source_unit="kg",
            target_unit="kWh",
            factor=13.9,
            relative_uncertainty=0.2,
            source="test heating value",
        )

        def mapping(name, *args, **kwargs):
            if name == key:
                return dict(
                    commodity_id="natural_gas", confidence=1, reason="test", conversion_proxy=proxy
                )

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            for k in (*FILES, "validation"):
                save(path / (k + ".json"), read(self.cases["D05"] / (k + ".json")))
            save(path / "publication.json", {"file": read(self.cases["D05"] / "task.json")["file"]})
            with patch.object(auto_mapping, "recommend", side_effect=mapping):
                _, original = prepare(path)
            save(path / "economic_mapping.json", mapping_snapshot(original))
            with patch.object(auto_mapping, "recommend", side_effect=AssertionError):
                project, profile = prepare(path)
            self.assertTrue(profile["ready"], profile["errors"])
        for reg in ("CN-JS", "EU-DEU"):
            samples = []
            for error in (0, 0.2):
                for route in profile["routes"]:
                    item = next(x for x in route["items"] if x["key"] == key)
                    item["unit_conversion_proxy"]["relative_uncertainty"] = error
                out, local, arrays = simulate(
                    self.db, project, profile, self.jobs[reg], 2024, 100, 42
                )
                samples.append(arrays)
                result = out["routes"][0]
                row = next(x for x in result["mapping"] if x["key"] == key)
                self.assertEqual("conversion_proxy" in row["audit"], reg == "CN-JS")
                entry = local["plants"][0]
                breakdown = costs.breakdown(entry, profile["routes"][0], result)[0]
                replay = attribution.calculate(
                    entry,
                    result["mapping"],
                    breakdown,
                    Draws(reg, 2024, 100, 42),
                    arrays["E4__R01"],
                )
                self.assertLess(replay["attribution"]["replay_error"], 1e-6)
            for exp in EXPERIMENTS:
                label = exp + "__R01"
                changed = not np.array_equal(samples[0][label], samples[1][label])
                self.assertEqual(changed, reg == "CN-JS" and exp in ("E3", "E4"), (reg, exp))

    def test_specific_inputs(self):
        p, f = prepare(self.cases["D02-"])
        self.assertFalse(f["comparable"])
        self.assertTrue(f["routes"][0]["linked_overhead"])
        items = economic_profile(f)["parameters"]
        self.assertEqual(
            {i["commodity_id"] for i in items if i["commodity_id"]},
            {"electricity"},
        )
        a, b = [
            simulate(self.db, p, f, self.jobs[reg], 2024, 100, 42) for reg in ("CN-JS", "EU-DEU")
        ]
        self.assertNotIn("pairs", a[0])
        for k in a[2]:
            if k.startswith(("E0__R02", "E1__R02")):
                self.assertFalse(np.array_equal(a[2][k], b[2][k]))
            elif k.endswith(("__R01", "__R03")) and k.startswith(("E0__", "E1__")):
                np.testing.assert_array_equal(a[2][k], b[2][k])
        p, f = prepare(self.cases["D18"])
        r = f["routes"][0]
        inputs = p["plants"][0]["plant"]["variable_opex_inputs"]
        self.assertAlmostEqual(
            r["power_mwh"],
            sum(inputs[k]["consumption"] for k in ("electrolysis_kWh", "capture_power_kWh"))
            * 365
            / 1000,
        )
        _, rows = self.materialize("D18")
        self.assertEqual(rows["electrolysis_kWh"]["parts"], rows["capture_power_kWh"]["parts"])
        self.assertNotIn("audit", rows["hydrogen_kg"])
        _, rows = self.materialize("D12")
        self.assertEqual(rows["labor_EUR"]["category"], "amount")
        self.assertEqual(rows["misc_balance_EUR"]["category"], "residual")
        self.assertNotIn("audit", rows["steam_kWhth"])
