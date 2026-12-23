import unittest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.routers.regional_tea import router


class RegionalAnalysisAPI(unittest.TestCase):
    url = "/regional-tea/analyses"

    @classmethod
    def setUpClass(cls):
        app = FastAPI()
        app.include_router(router)
        cls.client = TestClient(app)

    def test_invalid_analysis(self):
        for path in ["/unknown", "/unknown/files/archive", "/unknown/regions/CN-JS"]:
            self.assertEqual(self.client.get(self.url + path).status_code, 404)

    def test_snapshot_and_download(self):
        rows = self.client.get(self.url + "?paper=D12&year=2024").json()
        if not rows:
            self.skipTest("本地尚无 D12 分析")
        self.assertTrue(all(r["paper"] == "D12" and r["year"] == 2024 for r in rows))
        record = rows[0]
        path = self.url + "/" + record["analysis_id"]
        d = self.client.get(path).json()
        self.assertEqual(d["run"], record["run_id"])
        self.assertFalse(d["rank"] or d["paired"])
        region = d["regions"][0]
        self.assertEqual(self.client.get(path + "/regions/" + region["id"]).json(), region)
        self.assertEqual(
            self.client.get(path + "/files/data").json()["analysis_id"], record["analysis_id"]
        )
        for suffix in ["/files/unknown", "/regions/unknown"]:
            self.assertEqual(self.client.get(path + suffix).status_code, 404)
