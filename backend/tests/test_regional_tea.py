import unittest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.routers import regional_tea
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import os


class RegionalAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = FastAPI()
        app.include_router(regional_tea.router)
        cls.client = TestClient(app)

    def test_preview(self):
        self.assertIn("D09", self.client.get("/regional-tea").json()["papers"])
        self.assertEqual(
            self.client.get("/regional-tea/preview?paper=..&year=2024").status_code, 404
        )
        data = self.client.get("/regional-tea/preview?paper=D13&year=2024").json()
        self.assertTrue(data["profile"]["ready"])
        self.assertEqual(data["profile"]["mode"], "annual")
        self.assertEqual(len(self.client.get("/regional-tea").json()["regions"]), 82)

    def test_mapping_summary_exposes_unmatched_paper_price_inputs(self):
        summary = regional_tea.mapping_summary(
            {
                "routes": [
                    {
                        "id": "R01",
                        "name": "test route",
                        "items": [
                            {
                                "key": "净购电_MWh",
                                "kind": "input",
                                "commodity": "electricity",
                                "migration_method": "database_priority",
                                "mapping_advice": {
                                    "confidence": 0.99,
                                    "reason": "语义匹配",
                                },
                            },
                            {
                                "key": "生物质_MWh",
                                "kind": "input",
                                "commodity": None,
                                "migration_method": "paper_index",
                            },
                            {"key": "副产氧气_kg", "kind": "credit"},
                        ],
                    }
                ]
            }
        )
        self.assertEqual(
            (
                summary["mapped"],
                summary["api_suggested"],
                summary["paper_fallback"],
                summary["paper_migration"],
                summary["total"],
            ),
            (0, 1, 1, 0, 2),
        )
        suggested = next(item for item in summary["items"] if item["key"] == "净购电_MWh")
        self.assertEqual(suggested["status"], "api_suggested")
        fallback = next(item for item in summary["items"] if item["key"] == "生物质_MWh")
        self.assertEqual(fallback["status"], "paper_fallback")
        self.assertIn("地区间不体现", fallback["reason"])

    def test_mapping_summary_includes_annual_costs_and_distinguishes_migration(self):
        summary = regional_tea.mapping_summary(
            {
                "routes": [
                    {
                        "id": "R01",
                        "name": "annual cost route",
                        "items": [
                            {
                                "key": "H2_cost_year",
                                "kind": "annual",
                                "economic_type": "annual_amount",
                                "commodity": "hydrogen",
                                "migration_method": "annual_ratio",
                            },
                            {
                                "key": "unallocated_cost_year",
                                "kind": "residual",
                                "economic_type": "annual_amount",
                                "commodity": None,
                                "migration_method": "paper_index",
                            },
                            {"key": "fixed_capital", "kind": "fixed_capital"},
                        ],
                    }
                ]
            }
        )
        self.assertEqual(
            (summary["mapped"], summary["paper_migration"], summary["total"]),
            (1, 1, 2),
        )
        migration = next(item for item in summary["items"] if item["key"] == "unallocated_cost_year")
        self.assertEqual(migration["status"], "paper_migration")
        self.assertIn("年度费用按论文成本基准迁移", migration["reason"])

    def test_mapping_snapshot_freezes_database_linked_annual_costs(self):
        snapshot = regional_tea.mapping_snapshot(
            {
                "hashes": {"project": "input-digest"},
                "routes": [
                    {
                        "name": "annual route",
                        "items": [
                            {
                                "key": "CO2_cost_year",
                                "kind": "annual",
                                "economic_type": "annual_amount",
                                "target_unit": "kg",
                                "commodity": "CO2",
                                "evidence": {"basis": "annual cost / annual output"},
                            },
                            {"key": "fixed_capital", "kind": "fixed_capital"},
                        ],
                    }
                ],
            }
        )
        self.assertEqual(snapshot["input_hashes"], {"project": "input-digest"})
        self.assertEqual(len(snapshot["mappings"]), 1)
        self.assertEqual(snapshot["mappings"][0]["commodity"], "CO2")

    def test_real_annual_cost_case_reports_and_freezes_database_matches(self):
        from finacial_scenerio.regional_tea.profile import mapping_snapshot

        _, profile = regional_tea.prepare(regional_tea.case_paths()["D13"])
        summary = regional_tea.mapping_summary(profile)
        self.assertEqual(
            (
                summary["mapped"],
                summary["paper_migration"],
                summary["total"],
            ),
            (8, 8, 16),
        )
        snapshot = mapping_snapshot(profile)
        linked = [row for row in snapshot["mappings"] if row["commodity"]]
        self.assertEqual(len(linked), 8)
        self.assertEqual(
            {row["commodity"] for row in linked},
            {"hydrogen", "CO2"},
        )
        coverage = regional_tea.regional_quote_coverage(
            profile,
            [2024],
            {2024: ["CN-JS", "EU-DEU"]},
        )
        summary = regional_tea.mapping_summary(profile, coverage, opportunity_count=2)
        self.assertEqual(
            (summary["quote_available"], summary["quote_total"], summary["quote_missing"]),
            (12, 16, 4),
        )
        self.assertEqual(summary["quote_coverage"], 0.75)
        self.assertEqual(summary["modeled_quote_total"], 32)
        self.assertEqual(summary["modeled_quote_coverage"], 12 / 32)
        missing_hydrogen = next(
            item for item in summary["items"] if item["key"] == "H2_cost_year"
        )
        self.assertEqual(missing_hydrogen["quote_available"], 1)
        self.assertEqual(missing_hydrogen["quote_missing_regions"], ["CN-JS · 2024"])

    def test_annual_cost_preflight_reports_all_region_quote_coverage(self):
        import json

        source = regional_tea.case_paths()["D13"]
        task_id = "1" * 32
        version_id = "2" * 32
        version = {
            "id": version_id,
            "project": json.loads((source / "project.json").read_text()),
            "provenance": json.loads((source / "provenance.json").read_text()),
            "validation": json.loads((source / "validation.json").read_text()),
            "economic_evidence": json.loads((source / "parameters.json").read_text()),
        }
        version["validation"]["economics"] = json.loads(
            (source / "comparison.json").read_text()
        )
        with TemporaryDirectory() as tmp:
            manager = SimpleNamespace(
                root=Path(tmp),
                tasks={task_id: {"id": task_id, "status": "completed", "versions": [version]}},
                regional_batches=set(),
            )
            app = FastAPI()
            app.state.paper_jobs = manager
            app.include_router(regional_tea.router)
            response = TestClient(app).post(
                "/regional-tea/batches/preflight",
                json={
                    "paper_task_id": task_id,
                    "version_id": version_id,
                    "years": [2024],
                    "samples": 100,
                },
            )
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        mapping = data["economic_mapping"]
        self.assertTrue(data["ready"])
        self.assertEqual(
            (
                mapping["quote_available"],
                mapping["quote_total"],
                mapping["quote_missing"],
            ),
            (440, 656, 216),
        )
        self.assertAlmostEqual(mapping["quote_coverage"], 440 / 656)
        self.assertEqual(mapping["modeled_quote_total"], 16 * 82)
        self.assertAlmostEqual(mapping["modeled_quote_coverage"], 440 / (16 * 82))
        route_hydrogen = next(
            item
            for item in mapping["items"]
            if item["key"] == "H2_cost_year" and item["route"] == "R01"
        )
        self.assertEqual(route_hydrogen["quote_available"], 28)
        self.assertEqual(route_hydrogen["quote_total"], 82)
        self.assertIn("CN-JS · 2024", route_hydrogen["quote_missing_regions"])

    def test_distinct_prices_by_year_and_route(self):
        profile = {"routes": [{"id": "R01", "items": []}]}
        regions = {year: ["a", "b", "c"] for year in [2022, 2023, 2024]}
        values = {2022: {"a": 1, "b": 1, "c": 1}, 2023: {"a": 3, "b": 3, "c": 4},
                  2024: {"a": 4, "b": 5, "c": 6}}
        coverage = {("R01", "CO2_kg"): {"quotes": values, "effective": values}}
        stats = regional_tea.regional_variation(profile, coverage, regions)
        self.assertEqual([(v["level"], v["groups"]) for v in stats],
                         [("none", 1), ("limited", 2), ("full", 3)])
        profile["routes"].append({"id": "R02", "items": []})
        self.assertEqual(regional_tea.regional_variation(profile, coverage, regions)[2]["level"], "limited")

    def test_limit(self):
        body = dict(paper="D09", regions=["CN-JS"], year=2024, samples=200)
        for bad in [
            dict(samples=999999),
            dict(regions=["CN-JS"] * 83),
            dict(regions=["unknown"]),
            dict(regions=["CN-JS", "CN-JS"]),
        ]:
            self.assertEqual(
                self.client.post("/regional-tea/jobs", json={**body, **bad}).status_code, 422
            )

    def test_paper_version_multi_year_preflight_and_batch_submit(self):
        task_id = "a" * 32
        version_id = "b" * 32
        version = {
            "id": version_id,
            "project": {"project": {"name": "paper"}, "plants": []},
            "provenance": [],
            "validation": {
                "structure": True,
                "calculated": True,
                "economics": {"status": "calculated", "checks": [], "issues": []},
            },
            "economic_evidence": {"routes": []},
        }
        task = {"id": task_id, "status": "completed", "versions": [version]}
        body = {
            "paper_task_id": task_id,
            "version_id": version_id,
            "years": [2024, 2023],
            "samples": 100,
        }
        profile = {
            "ready": True,
            "name": "paper",
            "grade": "B",
            "errors": [],
            "routes": [{"year": 2020}],
            "gaps": [],
        }
        with TemporaryDirectory() as tmp:
            manager = SimpleNamespace(root=Path(tmp), tasks={task_id: task}, regional_batches=set())
            app = FastAPI()
            app.state.paper_jobs = manager
            app.include_router(regional_tea.router)
            client = TestClient(app)
            with patch.dict(os.environ, {"OPENPYTEA_PAPER_JOBS": tmp}), patch.object(
                regional_tea, "prepare", return_value=(None, profile)
            ), patch.object(
                regional_tea, "region_names", return_value={"CN-JS": "Jiangsu", "EU-DEU": "Germany"}
            ), patch.object(
                regional_tea, "scenario_catalog", return_value={"CN-JS": {}, "EU-DEU": {}}
            ), patch.object(
                regional_tea, "factors", return_value={"year": 2024}
            ), patch.object(
                regional_tea, "work_paper_batch", lambda *args: None
            ):
                preflight = client.post("/regional-tea/batches/preflight", json=body)
                self.assertEqual(preflight.status_code, 200)
                data = preflight.json()
                self.assertTrue(data["ready"])
                self.assertEqual(data["region_counts"], {"2024": 2, "2023": 2})
                self.assertIn(data["paper"], regional_tea.case_paths())

                self.assertEqual([v["level"] for v in data["variation"]], ["none", "none"])
                self.assertEqual(client.post("/regional-tea/batches", json=body).status_code, 409)
                submitted = client.post("/regional-tea/batches", json={**body, "acknowledge_uniform": True})
                self.assertEqual(submitted.status_code, 202)
                job = submitted.json()
                self.assertEqual(job["years"], [2024, 2023])
                self.assertEqual(job["total"], 4)
                self.assertEqual(
                    client.get("/regional-tea/jobs/" + job["id"]).json()["status"], "running"
                )
                regional_tea.jobs.pop(job["id"], None)

    def test_paper_batch_requires_a_published_verified_version(self):
        task_id = "c" * 32
        version_id = "d" * 32
        app = FastAPI()
        app.state.paper_jobs = SimpleNamespace(
            root=Path("/tmp"), tasks={task_id: {"id": task_id, "status": "running", "versions": []}}
        )
        app.include_router(regional_tea.router)
        client = TestClient(app)
        response = client.post(
            "/regional-tea/batches/preflight",
            json={
                "paper_task_id": task_id,
                "version_id": version_id,
                "years": [2024],
                "samples": 100,
            },
        )
        self.assertEqual(response.status_code, 409)

    def test_materialized_paper_package_passes_real_regional_preflight(self):
        import json

        source = regional_tea.case_paths()["D01"]
        task_id = "e" * 32
        version_id = "f" * 32
        version = {
            "id": version_id,
            "project": json.loads((source / "project.json").read_text()),
            "provenance": json.loads((source / "provenance.json").read_text()),
            "validation": json.loads((source / "validation.json").read_text()),
            "economic_evidence": json.loads((source / "parameters.json").read_text()),
        }
        version["validation"]["economics"] = json.loads((source / "comparison.json").read_text())
        task = {"id": task_id, "status": "completed", "versions": [version]}
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {"OPENPYTEA_PAPER_JOBS": tmp}):
            manager = SimpleNamespace(root=Path(tmp), tasks={task_id: task}, regional_batches=set())
            request = SimpleNamespace(
                app=SimpleNamespace(state=SimpleNamespace(paper_jobs=manager))
            )
            body = regional_tea.PaperBatchRequest(
                paper_task_id=task_id, version_id=version_id, years=[2024], samples=100
            )
            paper, case_path, profile, regions, errors = regional_tea.paper_batch_preflight(request, body)
            self.assertTrue(profile["ready"], profile["errors"])
            self.assertEqual(errors, [])
            self.assertEqual(len(regions[2024]), 82)
            self.assertIn(paper, regional_tea.case_paths())
            snapshot = json.loads((case_path / "economic_mapping.json").read_text())
            self.assertEqual(snapshot["version"], 2)
            self.assertEqual(snapshot["input_hashes"], profile["hashes"])
            self.assertTrue(snapshot["mappings"])

    def test_fixed_scenario_input_uses_no_regional_quote_or_price_draw(self):
        import json
        from finacial_scenerio.regional_tea import run as runner
        from finacial_scenerio.regional_tea.analysis import readers

        source = regional_tea.case_paths()["D01"]
        with TemporaryDirectory() as tmp, patch.object(runner, "OUT", Path(tmp) / "results"):
            case = Path(tmp) / "scenario"
            case.mkdir()
            for filename in ("project", "parameters", "provenance", "comparison", "validation"):
                data = json.loads((source / (filename + ".json")).read_text())
                if filename == "validation":
                    data["scenario"] = dict(name="Fixed CO2", basis="Test", modes={"0": {"co2_kg": "fixed"}})
                if filename == "project":
                    price = data["plants"][0]["plant"]["variable_opex_inputs"]["co2_kg"]["price"]
                (case / (filename + ".json")).write_text(json.dumps(data))
            _, profile = regional_tea.prepare(case)
            self.assertTrue(profile["ready"], profile["errors"])
            summary = regional_tea.mapping_summary(profile, opportunity_count=2)
            self.assertEqual(summary["fixed"], 1)
            self.assertEqual(summary["modeled_quote_total"], 2 * (summary["total"] - 1))
            result = readers.regional(runner.run(case, 2024, ["CN-JS", "EU-DEU"], 100))
            for region in result["regions"]:
                row = region["rows"][0]
                item = next(v for v in row["params"] if v["key"] == "co2_kg")
                self.assertEqual(item["match"], "固定价")
                self.assertEqual(item["value"], price)
                self.assertEqual(item["parts"], [])
                self.assertGreater(row["coverage"]["fixed_price"], 0)

    def test_scenario_reuses_unmodified_mappings_only(self):
        import json
        import shutil
        from finacial_scenerio.regional_tea import profile as profiles

        source = regional_tea.case_paths()["D01"]
        prefix = "paper-" + "a" * 32 + "-"
        with TemporaryDirectory() as tmp:
            parent = Path(tmp) / (prefix + "b" * 32)
            child = Path(tmp) / (prefix + "c" * 32)
            parent.mkdir()
            for filename in (*profiles.FILES, "validation"):
                shutil.copy(source / (filename + ".json"), parent)
            shutil.copytree(parent, child)
            _, original = regional_tea.prepare(parent)
            saved = regional_tea.mapping_snapshot(original)
            route_name = original["routes"][0]["name"]
            for row in saved["mappings"]:
                if row["route_name"] == route_name and row["key"] in ("electricity_kWh", "co2_kg"):
                    row["mapping_advice"] = dict(commodity_id=row["commodity"], confidence=0.98,
                                                 reason="prior verified match")
            (parent / "economic_mapping.json").write_text(json.dumps(saved))
            validation = json.loads((child / "validation.json").read_text())
            validation["scenario"] = dict(base="b"*32, name="Test", basis="Test",
                                           changes=[dict(route=0, op="edit", key="co2_kg")],
                                           modes={"0": {"co2_kg": "fixed"}})
            (child / "validation.json").write_text(json.dumps(validation))
            _, profile = regional_tea.prepare(child)
            items = {item["key"]: item for item in profile["routes"][0]["items"]}
            self.assertEqual(items["electricity_kWh"]["commodity"], "electricity")
            self.assertEqual(items["electricity_kWh"]["mapping_advice"]["reason"], "prior verified match")
            self.assertIsNone(items["co2_kg"]["commodity"])
            self.assertNotIn("mapping_advice", items["co2_kg"])
            self.assertEqual(profile["routes"][0]["band"], original["routes"][0]["band"])

    def test_preflight_matches_routes_by_name_when_evidence_order_differs(self):
        import json
        from tempfile import TemporaryDirectory

        source = regional_tea.case_paths()["D01"]
        with TemporaryDirectory() as tmp:
            case = Path(tmp) / "reordered"
            case.mkdir()
            for filename in ("project", "parameters", "provenance", "comparison", "validation"):
                data = json.loads((source / (filename + ".json")).read_text())
                if filename == "parameters":
                    data["routes"].reverse()
                elif filename == "validation":
                    data["base_trials"].reverse()
                (case / (filename + ".json")).write_text(json.dumps(data))

            _, profile = regional_tea.prepare(case)
            self.assertTrue(profile["ready"], profile["errors"])

    def test_paper_batch_runs_selected_years_sequentially_and_collects_results(self):
        uid = "1" * 32
        body = regional_tea.PaperBatchRequest(
            paper_task_id="2" * 32, version_id="3" * 32, years=[2024, 2022], samples=100
        )
        regional_tea.jobs[uid] = {"status": "running", "done": 0, "total": 4, "results": {}}
        with patch.object(
            regional_tea,
            "region_names",
            side_effect=lambda year: {
                2024: {"CN-JS": "Jiangsu", "EU-DEU": "Germany"},
                2022: {"CN-ZJ": "Zhejiang", "EU-FRA": "France"},
            }[year],
        ), patch.object(
            regional_tea,
            "run",
            side_effect=[SimpleNamespace(name="run-2024"), SimpleNamespace(name="run-2022")],
        ) as run, patch.object(
            regional_tea.publish, "analyze", side_effect=["analysis-2024", "analysis-2022"]
        ), patch.object(
            regional_tea.publish, "export"
        ):
            regional_tea.work_paper_batch(uid, body, "paper", Path("/unused"))
        state = regional_tea.jobs.pop(uid)
        self.assertEqual(state["status"], "complete")
        self.assertEqual(state["done"], 4)
        self.assertEqual(
            state["results"],
            {
                "2024": {"run": "run-2024", "analysis_id": "analysis-2024"},
                "2022": {"run": "run-2022", "analysis_id": "analysis-2022"},
            },
        )
        self.assertEqual([call.args[1] for call in run.call_args_list], [2024, 2022])

    def test_distribution_and_paired_samples(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import numpy as np

        with TemporaryDirectory() as tmp, patch.object(regional_tea, "OUT", Path(tmp)):
            uid = "a" * 32
            root = Path(tmp) / "D13" / "2024" / uid
            (root / "CN-JS").mkdir(parents=True)
            profile = {"routes": [{"id": "R01"}, {"id": "R02"}], "comparable": True, "grade": "B"}
            path = root / "scenario_profile.json"
            path.write_text(json.dumps(profile))
            x = np.array([100.0, 130.0, 137.0, 170.0])
            y = x + [-10, 0, 3, 20]
            np.savez_compressed(root / "CN-JS" / "samples.npz", E4__R01=x, E4__R02=y)

            def get(**kwargs):
                args = dict(
                    paper="D13", year=2024, run_id=uid, region="CN-JS", route="R02", experiment="E4"
                )
                return self.client.get("/regional-tea/distribution", params={**args, **kwargs})

            single = get().json()
            self.assertEqual(single["p50"], np.median(y))
            self.assertEqual(sum(b[1] for b in single["bins"]), len(y))
            self.assertEqual(
                get(subtract="R01").json()["box"],
                np.percentile(y - x, [0, 25, 50, 75, 100]).tolist(),
            )
            self.assertEqual(get(region="..").status_code, 404)
            self.assertEqual(get(route="R99").status_code, 404)
            self.assertEqual(get(run_id="..").status_code, 404)
            self.assertEqual(get(experiment="E1").status_code, 404)
            path.write_text(json.dumps({**profile, "comparable": False}))
            self.assertEqual(get(subtract="R01").status_code, 422)
            path.write_text(json.dumps({**profile, "grade": "C"}))
            self.assertEqual(get(subtract="R01").status_code, 422)
