"""Regression checks for the common dashboard, with optional local run snapshots."""
import math
import unittest

import numpy as np

from .analysis import attribution, costs, distributions, publish, readers
from .engine import Draws, EXPERIMENTS, compare, summary


class AnalysisMath(unittest.TestCase):
    def test_zero_and_bad_samples(self):
        self.assertIsNone(distributions.distribution(np.zeros(4), 4)["cv"])
        for values in [[1], [0, float("inf")]]:
            with self.assertRaises(ValueError):
                distributions.distribution(np.array(values), 2)

    def test_pair_direction_and_shared_win(self):
        values = {"A": np.array([0.0, 2.0, 1.0]), "B": np.array([4.0, 2.0, 1.0])}
        routes = [dict(id=k, stats={e: summary(v) for e in EXPERIMENTS}) for k, v in values.items()]
        archive = {e + "__" + key: v for e in EXPERIMENTS for key, v in values.items()}
        reg = dict(routes=routes, **compare(values))
        _, pairs, winners, _ = distributions.extract(reg, archive, 3, True)
        for e in EXPERIMENTS:
            s = pairs[0]["stats"][e]
            self.assertEqual(s["ties"], 2)
            self.assertAlmostEqual(s["probability"], 1 / 3)
            self.assertAlmostEqual(s["mean"], 4 / 3)
            self.assertAlmostEqual(winners[e]["A"], 2 / 3)
        archive["E4__B"] = values["A"]
        with self.assertRaises(ValueError):
            distributions.extract(reg, archive, 3, True)

    def test_shared_factor_and_symmetric_interaction(self):
        shares, var = attribution.effects(
            [(2, {"a": 0.2, "b": 0.2}), (1, {"a": 0.2, "b": 0.2})], {"a": "db", "b": "paper"}
        )
        self.assertAlmostEqual(shares["db"], 0.5)
        self.assertAlmostEqual(var, 9 * math.expm1(0.08))
        self.assertEqual(attribution.effects([(3, {})], {}), ({}, 0))


class PublishedAnalysis(unittest.TestCase):
    def get_run(self, paper):
        record = next(
            (
                r
                for r in publish.catalog()
                if r["source"] == "regional"
                and r["year"] == 2024
                and r["paper"] == paper
                and r["regions"] == 82
                and r["samples"] == 2000
                and r["seed"] == 42
            ),
            None,
        )
        if not record:
            self.skipTest(paper + " 本地运行未登记")
        return readers.read(publish.BASE / record["analysis_id"] / "data.json")

    def test_d01_replay(self):
        d = self.get_run("D01")
        old = readers.legacy(2024)
        lookup = {(r["id"], x["route"]): x for r in old["regions"] for x in r["rows"]}
        folder = publish.OUT / "D01" / "2024" / d["run"]
        raw = readers.read(folder / "results.json")
        for r in raw["regions"]:
            base = folder / r["id"]
            plants = readers.read(base / "project.json")["plants"]
            with np.load(base / "samples.npz") as samples:
                for entry, t, x in zip(plants, raw["profile"]["routes"], r["routes"], strict=True):
                    expected = lookup[r["id"], t["id"]]
                    cost, coverage, _ = costs.breakdown(entry, t, x)
                    draws = Draws(r["id"], 2024, d["samples"], d["seed"])
                    v = attribution.calculate(
                        entry, x["mapping"], cost, draws, samples["E4__" + t["id"]]
                    )
                    self.assertLess(v["attribution"]["replay_error"], 1e-6)
                    for key, values in [
                        ("cost", cost),
                        ("shares", v["shares"]),
                        ("drivers", v["drivers"]),
                    ]:
                        for k, value in expected[key].items():
                            self.assertAlmostEqual(value, values.get(k, 0), delta=1e-8)
                    self.assertAlmostEqual(
                        coverage["spec"] + coverage["donor"], expected["coverage"]["proxy"]
                    )

    def test_d13_comparisons(self):
        for r in self.get_run("D13")["regions"]:
            self.assertEqual(len(r["comparisons"]), 6)
            for e in EXPERIMENTS:
                self.assertAlmostEqual(sum(r["winners"][e].values()), 1)

    def test_boundaries(self):
        single = self.get_run("D04")
        self.assertFalse(single["paired"])
        for r in single["regions"]:
            x = r["rows"][0]
            w = x["waterfall"]
            self.assertAlmostEqual(
                w["base"] + sum(w["changes"].values()), x["stats"]["E0"]["mean"], delta=1e-6
            )
        self.assertIn("reason", self.get_run("D11")["regions"][0]["rows"][0]["waterfall"])
        fuel = self.get_run("D05")
        self.assertFalse(fuel["rank"])
        p = {m["key"]: m["match"] for m in fuel["regions"][0]["rows"][0]["params"]}
        self.assertEqual(p["natural_gas_DACC_kWh"], "C")
        self.assertNotEqual(p["electricity_kWh"], "C")

    def test_censored_cost(self):
        d = self.get_run("D12")
        self.assertFalse(d["rank"] or d["paired"])
        a = d["regions"][0]["rows"][0]["attribution"]
        self.assertGreater(a["zero_fraction"], 0)
        for group in a["standard_errors"].values():
            self.assertLessEqual(max(group.values()), 0.03)
