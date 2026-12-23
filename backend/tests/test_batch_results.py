import unittest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.routers import batch_results


class BatchAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = FastAPI()
        app.include_router(batch_results.router, prefix="/api")
        cls.client = TestClient(app)
        cls.path = "/api/batch-results/d01"

    def test_status_and_detail(self):
        with self.client as c:
            data = c.get(self.path).json()
            self.assertEqual(len(data["regions"]), 82)
            for status, n in data["counts"].items():
                items = c.get(self.path, params={"status": status}).json()["regions"]
                self.assertEqual(len(items), n)
                self.assertTrue(all(r["status"] == status for r in items))
            self.assertEqual(
                c.get(self.path + "/regions/CN-JS").json()["pairs"]["E4"]["gap_wins"], 19990
            )
            self.assertEqual(c.get(self.path + "/regions/invalid").status_code, 404)
            self.assertEqual(c.get(self.path + "?status=invalid").status_code, 422)
            self.assertEqual(c.post(self.path).status_code, 405)

    def test_exports(self):
        with self.client as c:
            for key, file in batch_results.FILES.items():
                self.assertEqual(c.get(self.path + "/export/" + key).content, file.read_bytes())
            self.assertEqual(c.get(self.path + "/export/missing").status_code, 404)

    def test_annual(self):
        with self.client as c:
            for year in range(2021, 2025):
                query = {"year": year}
                payload = c.get(self.path, params=query).json()
                self.assertEqual(payload["year"], year)
                self.assertEqual(len(payload["regions"]), 82)
                scope = c.get(self.path, params=dict(query, status="exploratory")).json()
                self.assertEqual(len(scope["regions"]), payload["counts"]["exploratory"])
                detail = c.get(self.path + "/regions/CN-YN", params=query).json()
                self.assertEqual(detail["status"], "exploratory")
                self.assertIn(f"-{year}-", str(detail["rows"][0]["params"]))
                self.assertIn(
                    f"{year} 年共筛查", c.get(self.path + "/export/report", params=query).text
                )
                self.assertEqual(
                    c.get(self.path + "/export/archive", params=query).content[:2], b"PK"
                )
            for route in ("", "/regions/CN-YN", "/export/report"):
                self.assertEqual(c.get(self.path + route + "?year=2020").status_code, 422)
