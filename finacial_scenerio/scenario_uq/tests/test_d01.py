import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run import (
    DB,
    OUT,
    ROUTES,
    CASE,
    read,
    plant,
    build,
    config,
    EconomicDatabase,
    localize,
    Draws,
    EXPERIMENTS,
    evaluate,
    np,
)
from paper_uq import evidence, validate, GSD
from migration import residual, resolve, factor_table


class D01Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = config("simulation")
        cls.project = read(CASE / "project.json")
        cls.paper = build()
        cls.db = EconomicDatabase(DB)
        cls.addClassCleanup(
            cls.db.__exit__, None, None, None
        )

    def local(self, region="CN-JS"):
        return localize(
            self.db,
            self.project,
            self.paper,
            region,
            2024,
            self.cfg["regions"][region],
        )

    def test_paper(self):
        self.assertEqual(len(self.paper), 10)
        self.assertEqual(
            len(
                [
                    r
                    for r in self.paper
                    if r["key"] == "deionized_water_m3"
                ]
            ),
            1,
        )
        self.assertEqual(
            len(
                read(CASE / "comparison.json")[
                    "coverage_gaps"
                ]
            ),
            8,
        )
        self.assertEqual(
            [
                r["matrix"]
                for r in self.paper
                if r["key"] == "electricity_kWh"
            ],
            ["PM-08"] * 2,
        )
        for r in self.paper:
            self.assertAlmostEqual(
                r["value"], r["mean"], places=5
            )

    def test_evidence_guard(self):
        for key, bad in [
            ("value", -1),
            ("id", "untracked"),
            ("scores", dict(R=0, C=2, S=1, B=1)),
        ]:
            result = read(
                OUT / "paper_uq/pedigree_assessment.json"
            )
            result["items"][0][key] = bad
            with self.assertRaises(ValueError):
                validate(evidence(), result)

    def test_residual_only(self):
        s = math.log(GSD["S"][3])
        self.assertEqual(
            residual(
                {"S": 4}, [dict(component="S", log_sigma=s)]
            )["S"],
            0,
        )
        x = residual(
            {"S": 4}, [dict(component="S", log_sigma=0.1)]
        )["S"]
        self.assertAlmostEqual(x * x + 0.01, s * s)

    def test_replacement(self):
        for reg in self.cfg["regions"]:
            project, records = self.local(reg)
            self.assertEqual(
                [
                    sum(r["kind"] == k for r in records)
                    for k in "ABC"
                ],
                [2, 3, 5],
            )
            for r in records:
                groups = {x["group"] for x in r["parts"]}
                self.assertEqual(
                    "paper" in groups, r["kind"] == "C"
                )
                if r["kind"] == "A":
                    self.assertEqual(groups, {"db"})
                if r["key"] == "deionized_water_m3":
                    self.assertAlmostEqual(
                        r["value"],
                        14
                        * 143.857336014607
                        / 118.690501577197,
                    )
            self.assertEqual(
                project["plants"][0]["plant"]["loc_factor"],
                1,
            )
        self.assertEqual(
            read(CASE / "project.json"), self.project
        )

    def test_tariff_and_missing(self):
        p = next(
            r
            for r in self.paper
            if r["key"] == "electricity_kWh"
        )
        with self.assertRaises(ValueError):
            resolve(
                self.db,
                p,
                "CN-JS",
                2024,
                dict(tariff="wrong"),
                factor_table(2024),
            )
        missing = resolve(
            self.db,
            dict(key="unknown", route="GAP"),
            "CN-JS",
            2024,
            {},
            factor_table(2024),
        )
        self.assertEqual(missing["kind"], "D")
        self.assertNotIn("value", missing)

    def test_paired_and_isolated(self):
        _, records = self.local()
        a, b = [
            [r for r in records if r["route"] == name]
            for name in ROUTES
        ]
        draws = Draws("CN-JS", 2024, 512, 42)
        for exp, g in EXPERIMENTS.items():
            x, y = draws.sample(a, g), draws.sample(b, g)
            for k in ("electricity_kWh", "co2_kg"):
                np.testing.assert_array_equal(x[k], y[k])
            self.assertEqual(
                np.ptp(x["electricity_kWh"]) > 0,
                exp in ("E1", "E4"),
            )
            self.assertEqual(
                np.ptp(x["fixed_capital"]) > 0,
                exp in ("E2", "E3", "E4"),
            )
            self.assertEqual(
                np.ptp(y["deionized_water_m3"]) > 0,
                exp in ("E2", "E3", "E4"),
            )
        self.assertLess(
            abs(
                np.corrcoef(
                    x["fixed_capital"], y["fixed_capital"]
                )[0, 1]
            ),
            0.95,
        )

    def test_engine_replay(self):
        for reg in self.cfg["regions"]:
            project, records = self.local(reg)
            folder = OUT / (reg + "_2024")
            self.assertEqual(
                project, read(folder / "project.json")
            )
            result = read(folder / "results.json")
            with np.load(folder / "samples.npz") as samples:
                for route, entry in zip(
                    ROUTES, project["plants"]
                ):
                    rows = [
                        r
                        for r in records
                        if r["route"] == route
                    ]
                    # Archived D01 samples used independent regional paper draws.
                    # Only replay those samples with their original random streams.
                    if "paper_draw_scope" not in result:
                        for row in rows:
                            for part in row["parts"]:
                                if part["group"] == "paper":
                                    part.setdefault("scope", reg)
                    draws = Draws(reg, 2024, 47, 42).sample(
                        rows, EXPERIMENTS["E4"]
                    )
                    y, error = evaluate(
                        entry, rows, draws, batch=17
                    )
                    self.assertLess(error, 1e-8)
                    np.testing.assert_allclose(
                        y, samples["E4__" + route][:47]
                    )
                    np.testing.assert_allclose(
                        samples["E0__" + route],
                        1000
                        * plant(
                            entry
                        ).calculate_levelized_cost(),
                    )
                    stat = result["variance"][route]
                    self.assertAlmostEqual(
                        sum(stat["shares"].values()), 1
                    )
                    self.assertLess(
                        abs(
                            samples["E4__" + route].std()
                            / stat["std"]
                            - 1
                        ),
                        0.03,
                    )
                    self.assertLess(
                        abs(
                            samples["E4__" + route].mean()
                            - stat["mean"]
                        ),
                        4
                        * stat["std"]
                        / math.sqrt(self.cfg["samples"]),
                    )
                for p in result["paired"]:
                    exp = p["experiment"]
                    self.assertEqual(
                        p["gap_wins"],
                        np.count_nonzero(
                            samples[exp + "__GAP"]
                            < samples[
                                exp + "__Electrolysis"
                            ]
                        ),
                    )
