"""Publish audited, reusable price marginals separately from original observations."""
from contextlib import closing
from math import hypot
from pathlib import Path
import sqlite3
import json
from economic_uq.uncertainty import summarize

PROXY_DB = Path(__file__).resolve().parents[1] / "proxy/database/economic_proxies.sqlite"


def publish_proxies(data):
    PROXY_DB.parent.mkdir(parents=True, exist_ok=True)
    year = data["year"]

    def encode(v):
        return json.dumps(v, ensure_ascii=False, allow_nan=False)

    with closing(sqlite3.connect(PROXY_DB)) as db, db:
        db.executescript(
            """
        CREATE TABLE IF NOT EXISTS calibration(year INTEGER PRIMARY KEY, tag TEXT, diagnostics TEXT);
        CREATE TABLE IF NOT EXISTS economic_proxies(
          target_year INTEGER, target_region TEXT, commodity_id TEXT, target_spec TEXT,
          proxy_method TEXT, proxy_region TEXT, source_price_id TEXT, factor REAL,
          proxy_value REAL, unit TEXT, baseline_statistic TEXT, distribution TEXT,
          log_sigma REAL, p05 REAL,p50 REAL,p95 REAL, pedigree_scores TEXT,
          validation_error REAL, api_model TEXT, review_status TEXT, proxy_reason TEXT, audit TEXT,
          PRIMARY KEY(target_year,target_region,commodity_id,target_spec));
        """
        )
        db.execute(
            "INSERT OR REPLACE INTO calibration VALUES (?,?,?)",
            (year, data["tag"], encode(data["proxy_pool"])),
        )
        db.execute("DELETE FROM economic_proxies WHERE target_year=?", (year,))
        for region in data["regions"]:
            for row in region["rows"][:1]:
                for p in row["params"]:
                    if p["kind"] != "B":
                        continue
                    item = p["commodity"]
                    spec = {
                        "electricity": "110 kV / 两部制"
                        if region["id"].startswith("CN")
                        else "IG / X_VAT",
                        "carbon_dioxide": "纯 CO₂ 进厂",
                        "carbon_dioxide_liquid": "纯 CO₂ 进厂",
                        "activated_carbon": "Norit / D01",
                    }[item]
                    a = p.get("proxy", {})
                    api = a.get("advice", {})
                    stat = summarize(
                        p["value"], p["statistic"], hypot(*(v["sigma"] for v in p["parts"]))
                    )
                    db.execute(
                        "INSERT INTO economic_proxies VALUES (" + ",".join("?" * 22) + ")",
                        (
                            year,
                            region["id"],
                            item,
                            spec,
                            a.get("method", "local"),
                            p["origin"],
                            p["audit"]["price_id"],
                            a.get("factor", 1),
                            p["value"],
                            p["unit"],
                            p["statistic"],
                            "lognormal",
                            stat["log_sigma"],
                            stat["p05"],
                            stat["p50"],
                            stat["p95"],
                            encode(p["scores"]),
                            a.get("calibration", {}).get("rmse_log"),
                            api.get("model"),
                            api.get("review", "规则匹配"),
                            p["reason"] + api.get("reason", ""),
                            encode(p),
                        ),
                    )
