"""Integration checks against the completed 2024 demonstration batch."""
import unittest
import sys
import sqlite3
import math
from pathlib import Path
from contextlib import closing

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from collect import DBPATH, TARGET, read, ROOT, CLASSES
from batch import plan, DB, EconomicDatabase, compute
from openpyxl import load_workbook


class Results(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = read(TARGET / "data/dashboard_data.json")
        cls.regions = {r["id"]: r for r in cls.data["regions"]}
        cls.books = {
            p.stem: load_workbook(p, data_only=True) for p in (TARGET / "excel").glob("*.xlsx")
        }

    def test_scope(self):
        with EconomicDatabase(DB) as db:
            jobs, pool = plan(db)
        self.assertEqual(len(jobs), 82)
        self.assertEqual(self.data["counts"], dict(primary=28, proxy=38, missing=16))
        self.assertEqual(self.regions["CN-AH"]["settings"]["power_region"], pool[len(pool) // 2][1])
        self.assertIn("大工业", self.regions["CN-ZJ"]["settings"]["tariff"])
        self.assertEqual(self.regions["EU-GBR"]["rows"], [])
        self.assertEqual(self.regions["EU-CZE"]["settings"]["tariff"], "IF")
        self.assertEqual(self.regions["CN-GD"]["status"], "proxy")
        self.assertEqual(self.regions["EU-ALB"]["rows"][0]["params"][0]["match"], "C")

    def test_cache(self):
        self.assertEqual(compute(self.regions["CN-JS"], self.data["tag"], False), "cached")

    def test_db(self):
        with closing(sqlite3.connect(DBPATH.as_uri() + "?mode=ro", uri=True)) as db:
            for table, n in dict(
                regions=82,
                scenario_results=660,
                technology_comparisons=330,
                parameter_sources=660,
                sample_files=66,
                cost_components=660,
                data_quality=396,
            ).items():
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], n)
            self.assertFalse(
                db.execute(
                    "select 1 from scenario_results where p05>p50 or p50>p95 or n<>20000 or mean<=0"
                ).fetchall()
            )

    def test_histograms(self):
        for r in self.regions.values():
            for x in r["rows"]:
                for s in list(x["stats"].values()) + list(r["pairs"].values()):
                    self.assertEqual(sum(n for _, n in s["bins"]), s["n"])
                self.assertAlmostEqual(sum(x["cost"].values()), x["stats"]["E0"]["mean"])
                for field in ("coverage", "shares", "drivers"):
                    self.assertAlmostEqual(sum(x[field].values()), 1)
            if r["rows"]:
                for k in ("electricity_kWh", "co2_kg"):
                    a, b = [next(p for p in x["params"] if p["key"] == k) for x in r["rows"]]
                    self.assertEqual(a["parts"], b["parts"])
                    self.assertEqual(a["value"], b["value"])

    def test_regression(self):
        for code in ("CN-JS", "EU-DEU"):
            src = ROOT / "outputs/scenario-uq/D01" / (code + "_2024") / "results.json"
            self.assertEqual(read(TARGET / "scenarios" / code / "results.json"), read(src))

    def test_workbooks(self):
        self.assertEqual(len(self.books), 4)
        for book in self.books.values():
            for sheet in book:
                for row in sheet.iter_rows(min_row=7, min_col=2):
                    self.assertFalse(any(c.data_type == "e" for c in row))
                    v = [c.value for c in row]
                    if sheet.title == "未量化费用":
                        continue
                    r = self.regions[v[0]]
                    if sheet.title == "地区覆盖":
                        self.assertEqual(CLASSES[r["status"]], v[2])
                        continue
                    if sheet.title == "配对成本差":
                        self.assertAlmostEqual(v[-1], r["pairs"][v[3]]["probability"])
                        continue
                    x = r["rows"][0 if v[3] == "GAP" else 1]
                    if sheet.title == "综合成本":
                        self.assertAlmostEqual(v[7], x["stats"]["E4"]["p50"])
                        self.assertAlmostEqual(v[-1], x["stats"]["E4"]["cv"])
                    if sheet.title == "分组实验":
                        self.assertAlmostEqual(v[5], x["stats"][v[4]]["mean"])
                    if sheet.title == "成本构成":
                        self.assertAlmostEqual(v[-1], x["stats"]["E0"]["mean"])
                    if sheet.title in ("成本覆盖", "方差来源", "参数贡献"):
                        self.assertAlmostEqual(v[-1], 1)
                    if sheet.title == "参数换算":
                        self.assertTrue(math.isclose(v[8] - v[7], v[9], abs_tol=1e-7))
                    if sheet.title == "参数分布":
                        p = next(m for m in x["params"] if self.data["labels"][m["key"]] == v[4])
                        self.assertTrue(math.isclose(p["sample"]["mean"], v[6]))
