"""Integration with the four independent, cached D01 deliveries."""
import sys
import unittest
import sqlite3
import json
from pathlib import Path
from statistics import median
from contextlib import closing
from zipfile import ZipFile

import numpy as np
from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from batch import ROOT, DB, EconomicDatabase, read
from proxy.advisor import YEARS, evidence, advice, validate
from proxy_store import PROXY_DB
from sampling import Draws

OUT = ROOT / "outputs/scenario-uq-annual/D01"


class Annual(unittest.TestCase):
    def test_api_limits(self):
        with EconomicDatabase(DB) as db:
            for group in ("CN", "EU", "materials"):
                data = evidence(db, group)
                rows = advice(db, group)
                self.assertEqual(set(rows), set(data["missing"]))
                original = {
                    k: {i: v[i] for i in ("G", "S", "method", "donor", "reason")}
                    for k, v in rows.items()
                }
                first = next(iter(original))
                for bad in (dict(price=0.1), dict(G=9), dict(method="donor", donor="EU-FAKE")):
                    with self.assertRaises(ValueError):
                        validate(data, {**original, first: {**original[first], **bad}})

    def test_price_provenance(self):
        with closing(
            sqlite3.connect(PROXY_DB.as_uri() + "?mode=ro", uri=True)
        ) as db, EconomicDatabase(DB) as econ:
            db.row_factory = sqlite3.Row
            self.assertEqual(db.execute("pragma integrity_check").fetchone()[0], "ok")
            for year in YEARS:
                m = read(OUT / str(year) / "manifest.json")
                self.assertEqual(
                    db.execute("SELECT tag FROM calibration WHERE year=?", (year,)).fetchone()[0],
                    m["tag"],
                )
                prices = list(
                    db.execute("select * from economic_proxies where target_year=?", (year,))
                )
                self.assertGreater(len(prices), 164)
                for row in prices:
                    p = json.loads(row["audit"])
                    source = econ.db.execute(
                        "SELECT * FROM economic_prices WHERE price_id=?", (row["source_price_id"],)
                    ).fetchone()
                    self.assertEqual(source["year"], year)
                    self.assertEqual(source["commodity_id"], row["commodity_id"])
                    self.assertAlmostEqual(
                        row["proxy_value"],
                        source["value"] * row["factor"] * p["audit"]["fx_factor"],
                    )
                    self.assertLess(row["p05"], row["p50"])
                    self.assertLess(row["p50"], row["p95"])
                    self.assertGreaterEqual(row["log_sigma"] + 1e-12, row["validation_error"] or 0)
                    if row["commodity_id"] == "carbon_dioxide":
                        self.assertIsNone(row["validation_error"])
                        self.assertIn("无法校准", row["proxy_reason"])
                        self.assertGreater(row["log_sigma"], 0)
                    if row["proxy_method"] == "median":
                        pool = m["proxy_pool"]["pools"][
                            row["target_region"][:2] + "/" + row["commodity_id"]
                        ]
                        self.assertAlmostEqual(
                            median(v[1] for v in pool["prices"].values()),
                            source["value"] * row["factor"],
                        )
                    if row["proxy_method"] == "band":
                        self.assertEqual(source["region_id"], row["target_region"])
                        fit = m["proxy_pool"]["bands"][source["variant"]]
                        self.assertEqual(row["factor"], fit["factor"])
                        self.assertEqual(len(fit["errors"]), fit["n"])

    def test_annual_outputs(self):
        for year in YEARS:
            folder = OUT / str(year)
            data = read(folder / "data/dashboard_data.json")
            self.assertEqual(data["year"], year)
            self.assertEqual(read(folder / "failed_scenarios.json"), [])
            self.assertEqual(read(folder / "validation.json")["lcop_samples"], 16400000)
            self.assertEqual(len(list((folder / "figures").glob("*.png"))), 11)
            self.assertEqual(len(list((folder / "excel").glob("*.xlsx"))), 4)
            self.assertEqual(len(data["regions"]), 82)
            self.assertIn(f"{year} 年共筛查", (folder / "report.md").read_text())
            with ZipFile(folder / f"D01-{year}.zip") as z:
                self.assertIsNone(z.testzip())
                for p in (folder / "excel").glob("*.xlsx"):
                    self.assertEqual(z.read("excel/" + p.name), p.read_bytes())
                    book = load_workbook(p, read_only=True, data_only=True)
                    for sheet in book:
                        for line in sheet.iter_rows(min_row=7, min_col=2):
                            self.assertFalse(any(c.data_type == "e" for c in line))
                            if sheet.title == "综合成本":
                                code, _, _, tech, _, _, _, p50, *rest = [c.value for c in line]
                                r = next(r for r in data["regions"] if r["id"] == code)
                                stat = r["rows"][int(tech != "GAP")]["stats"]["E4"]
                                self.assertAlmostEqual(p50, stat["p50"])
                                self.assertAlmostEqual(rest[-1], stat["cv"])
                    book.close()
            for r in data["regions"]:
                self.assertEqual(len(r["rows"]), 2)
                for x in r["rows"]:
                    self.assertEqual(set(x["stats"]), {"E0", "E1", "E2", "E3", "E4"})
                    self.assertAlmostEqual(sum(x["coverage"].values()), 1)
                    self.assertAlmostEqual(sum(x["cost"].values()), x["stats"]["E0"]["mean"])
                    for s in x["stats"].values():
                        self.assertEqual(s["n"], 20000)
                        self.assertEqual(sum(v for k, v in s["bins"]), 20000)

    def test_donor_noise(self):
        for year in YEARS:
            folder = OUT / str(year)
            p = next(
                p
                for p in read(folder / "scenarios/CN-YN/mapping.json")
                if p["key"] == "electricity_kWh"
            )
            origin = p["proxy"]["source"]
            q = next(
                p
                for p in read(folder / f"scenarios/{origin}/mapping.json")
                if p["key"] == "electricity_kWh"
            )
            a, b = [Draws(r, year, 100, 42) for r in ("CN-YN", origin)]
            np.testing.assert_array_equal(a.multiplier(p, ["db"]), b.multiplier(q, ["db"]))
            self.assertFalse(
                np.array_equal(a.multiplier(p, ["transfer"]), b.multiplier(q, ["transfer"]))
            )
