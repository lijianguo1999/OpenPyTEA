import math, unittest, tempfile, sys, sqlite3, json
from pathlib import Path
from copy import deepcopy

HOME = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HOME / "src"))
sys.path.insert(0, str(HOME.parents[1] / "backend"))
from economic_uq import EconomicDatabase, OpenPyTEAAdapter
from economic_uq.database import build, inputs, digest
from economic_uq.uncertainty import summarize, evaluate
from economic_uq.excel import verify
from app.scenarios.catalog import read_catalog
from economic_uq.importers import CN, EU


class Checks(unittest.TestCase):
    def setUp(self):
        self.db = EconomicDatabase(HOME / "database/economic_scenarios.sqlite")
        self.addCleanup(self.db.close)
        self.sql = self.db.db
        self.adapter = OpenPyTEAAdapter(self.db)

    def test_catalog(self):
        scenarios, prices = read_catalog((CN, EU), None)
        stored = {
            (key, book, sheet, cell): (value, unit)
            for key, book, sheet, cell, value, unit in self.sql.execute(
                "SELECT scenario_id,workbook,sheet,cell,value,currency||'/'||unit FROM prices JOIN scenarios USING(region_id,year)"
            )
        }
        reference = {
            (key, p["workbook"], p["sheet"], p["cell"]): (
                p["value"],
                p["unit"],
            )
            for key, v in prices.items()
            for p in v
        }
        self.assertEqual((len(scenarios), len(reference)), (328, 13834))
        self.assertEqual(reference, stored)
        self.assertEqual(
            self.sql.execute("select count(*) from regions").fetchone()[0],
            82,
        )
        self.assertEqual(
            self.sql.execute("pragma foreign_key_check").fetchall(),
            [],
        )

    def test_rebuild(self):
        manifest = json.loads((HOME / "database/manifest.json").read_text())
        self.assertEqual(inputs(), manifest["files"])
        with tempfile.TemporaryDirectory(dir=HOME) as folder:
            root = Path(folder)
            for name in [
                "reports",
                "database",
                "calibration",
            ]:
                (root / name).mkdir()
            meta = build(root)
            self.assertEqual(
                meta["database_sha256"],
                digest(HOME / "database/economic_scenarios.sqlite"),
            )

    def test_moments(self):
        for p in self.sql.execute("select * from prices where distribution is not null"):
            self.assertTrue(p["p05"] < p["p50"] < p["p95"])
            self.assertAlmostEqual(
                p["mean"] / p["median"],
                math.exp(p["log_sigma"] ** 2 / 2),
            )
            self.assertTrue(math.isclose(p[p["baseline_statistic"]], p["value"]))
            self.assertAlmostEqual(p["std"] / p["mean"], p["cv"])
            self.assertAlmostEqual(math.log(p["gsd"]), p["log_sigma"])
            self.assertAlmostEqual(p["p05"] * p["p95"] / p["p50"] ** 2, 1)
        self.assertRaises(ValueError, summarize, 0, "median", 0.1)
        self.assertRaises(ValueError, summarize, 2, "unknown", 0.1)

    def test_query(self):
        self.assertRaises(
            LookupError,
            self.db.get_price,
            "CN-JS",
            2024,
            "electricity",
        )
        self.assertRaises(
            LookupError,
            self.db.get_price,
            "CN-JS",
            2020,
            "electricity",
        )
        self.assertEqual(
            self.db.get_price("德国", 2024, "electricity", variant="IG").details["cell"],
            "L452",
        )
        p = self.db.get_price("CN-JS", 2024, "carbon_dioxide_liquid")
        self.assertEqual(self.db.source(p.price_id)["cell"], "H3405")
        self.assertEqual(p.uncertainty["baseline_statistic"], "mean")
        other = self.db.get_price("CN-XJ", 2024, "carbon_dioxide_liquid")

        def factors(x):
            return {v["component"]: v["shared_factor_id"] for v in x.components}

        self.assertEqual(factors(p)["R"], factors(other)["R"])
        self.assertNotEqual(factors(p)["G"], factors(other)["G"])

    def test_specs_and_components(self):
        self.assertRaises(LookupError, self.db.get_price, "CN-JS", 2024, "carbon_dioxide")
        self.assertRaises(
            LookupError, self.db.get_price, "EU-DEU", 2024, "carbon_dioxide_liquid"
        )
        self.assertEqual(
            self.sql.execute(
                """SELECT count(*) FROM
          (SELECT price_id FROM prices JOIN uncertainty_components USING(price_id)
           WHERE distribution IS NOT NULL GROUP BY price_id
           HAVING abs(sum(uncertainty_components.log_sigma*uncertainty_components.log_sigma)-
           prices.log_sigma*prices.log_sigma)>1e-10)"""
            ).fetchone()[0],
            0,
        )
        koh = self.db.get_price("CN-SH", 2024, "potassium_hydroxide")
        self.assertEqual(koh.value, 7.0322)
        self.assertEqual(self.db.source(koh.price_id)["raw"]["中位价"], 7)
        self.assertEqual({p["component"] for p in koh.components}, {"CGS", "R", "T"})

    def test_adapter(self):
        p = self.db.get_price("CN-JS", 2024, "carbon_dioxide_liquid")
        f = self.adapter.to_price_config
        self.assertRaises(ValueError, f, p, currency="USD", unit="kg")
        self.assertRaises(ValueError, f, p, currency="CNY", unit="MWh")
        q = f(p, currency="USD", unit="t", fx={"CNY": 1 / 7.2})
        self.assertAlmostEqual(q["price"], 280 / 7.2)
        self.assertAlmostEqual(
            q["price_uncertainty"]["loc"],
            p.uncertainty["log_mu"] + math.log(1000 / 7.2),
        )
        for dist in ("empirical", None):
            p.uncertainty["distribution"] = dist
            self.assertRaises(ValueError, f, p, currency="CNY", unit="kg")
        self.assertEqual(
            f(
                p,
                currency="CNY",
                unit="kg",
                enable_uncertainty=False,
            )["price"],
            0.28,
        )

    def test_modes(self):
        cfg = deepcopy(self.db.config)
        p = self.db.get_price("CN-JS", 2024, "carbon_dioxide_liquid")
        fields = dict(p.details, raw=self.db.source(p.price_id)["raw"])
        cfg["distribution_rules"]["mode"] = "calibrated"
        self.assertEqual(evaluate(fields, cfg, {})[2][2], "unquantified")
        cfg["distribution_rules"]["mode"] = "prior"
        sigma = evaluate(fields, cfg, {})[2][8]
        cfg["pedigree_factors"]["G"][3] = 1.6
        self.assertGreater(evaluate(fields, cfg, {})[2][8], sigma)

    def test_calibration(self):
        n, mdape = self.sql.execute(
            "select n,mdape from calibration_models where model='IG/2024'"
        ).fetchone()
        self.assertEqual(n, 23)
        self.assertAlmostEqual(mdape, 0.0696, places=4)
        self.assertEqual(
            self.sql.execute(
                "select count(*) from validation_results where model='province/carbon_dioxide_liquid'"
            ).fetchone()[0],
            0,
        )

    def test_excel(self):
        verify(HOME)
