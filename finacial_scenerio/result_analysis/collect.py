"""Verify completed regions, then publish searchable tables and the UI payload."""
import sqlite3
import json
from contextlib import closing
from itertools import combinations
from math import comb, exp, expm1
import numpy as np
from batch import CASE, TARGET, HERE, ROOT, read, save, sha, fingerprint

from paths import DBPATH, ANNUAL, YEAR
from proxy_store import publish_proxies

ROUTES = ["GAP", "Electrolysis"]
LABELS = {
    "fixed_capital": "年化资本",
    "fixed_opex": "固定费用",
    "electricity_kWh": "电力",
    "co2_kg": "CO₂",
    "activated_charcoal_norit_kg": "活性炭",
    "deionized_water_m3": "去离子水",
    "shared": "共享因子",
}
ANNUITY = 0.10 / (1 - 1.1**-20) / 34000
CLASSES = {"primary": "主排名", "proxy": "代理估算", "missing": "数据不足"}


if ANNUAL:
    CLASSES["exploratory"] = "探索性情景"


def contribution(records, weights):
    """Exact Shapley by input. Assign multi-input factor IDs to their own group."""
    ids = {}
    terms = []
    fc = next(r for r in records if r["key"] == "fixed_capital")
    for r in records:
        key = r["key"]
        for p in r["parts"]:
            ids.setdefault(p["id"], set()).add(key)
        if key == "fixed_opex":
            terms.append(
                (
                    r["linked"] / 34000,
                    fc["parts"] + [p for p in r["parts"] if p["group"] == "paper"],
                )
            )
        m = (r["value"] - r["linked"]) * weights[key]
        if r["statistic"] == "median":
            m *= exp(sum(p["sigma"] ** 2 for p in r["parts"]) / 2)
        terms.append((m, r["parts"]))
    owners = {i: next(iter(k)) if len(k) == 1 else "shared" for i, k in ids.items()}
    groups = sorted(set(owners.values()))
    n = len(groups)
    var = {}
    for count in range(n + 1):
        for selected in combinations(groups, count):
            vectors = [
                (m, {p["id"]: p["sigma"] for p in pp if owners[p["id"]] in selected})
                for m, pp in terms
            ]
            var[frozenset(selected)] = sum(
                a * b * expm1(sum(v * vb.get(k, 0) for k, v in va.items()))
                for a, va in vectors
                for b, vb in vectors
            )
    total = var[frozenset(groups)]
    return {
        k: sum((var[s | {k}] - v) / n / comb(n - 1, len(s)) for s, v in var.items() if k not in s)
        / total
        for k in groups
    }, total


def distribution(x):
    # Sparse fixed-width bins with real centers, in USD/t.
    i, n = np.unique(np.floor(x / 25).astype(int), return_counts=True)
    return [[float(a * 25 + 12.5), int(b)] for a, b in zip(i, n)]


def extract(job, manifest):
    rid = job["id"]
    folder = TARGET / "scenarios" / rid
    sample = TARGET / "samples" / (rid + ".npz")
    paths = [sample, *(folder / f for f in ("results.json", "mapping.json", "project.json"))]
    if read(folder / "complete.json") != dict(
        tag=manifest["tag"], checksums=[sha(p) for p in paths]
    ):
        raise ValueError("Incomplete or stale region " + rid)
    result, maps, project = map(read, paths[1:])
    scores = {a["id"]: a["scores"] for a in read(TARGET / "paper_uq/paper_uncertainty.json")}
    for row in maps:
        row["paper_scores"] = scores[row["paper_id"]]
    if YEAR == 2024 and rid in ("CN-JS", "EU-DEU"):
        original = ROOT / "outputs/scenario-uq/D01" / (rid + "_2024") / "results.json"
        if original.exists() and read(original) != result:
            raise ValueError("Regression " + rid)
    with np.load(sample) as samples:
        rows = []
        for k in ("electricity_kWh", "co2_kg"):
            np.testing.assert_array_equal(samples["GAP__" + k], samples["Electrolysis__" + k])
        for group in result["paired"]:
            expid = group["experiment"]
            diff = samples[expid + "__Electrolysis"] - samples[expid + "__GAP"]
            np.testing.assert_equal(group["gap_wins"], np.count_nonzero(diff > 0))
            group["bins"] = distribution(diff)
        for route, entry in zip(ROUTES, project["plants"], strict=True):
            weights = {
                k: v["consumption"] / 100 for k, v in entry["plant"]["variable_opex_inputs"].items()
            }
            weights.update(fixed_capital=ANNUITY, fixed_opex=1 / 34000)
            params = [m for m in maps if m["route"] == route]
            cost = {m["key"]: weights[m["key"]] * m["value"] for m in params}
            total = sum(cost.values())
            coverage = dict(local=0.0, proxy=0.0, paper=0.0)
            for m in params:
                cat = {"A1": "local", "A2": "proxy", "B1": "proxy", "C": "paper"}[m["match"]]
                coverage[cat] += cost[m["key"]] / total
            stats = {}
            for s in result["results"]:
                if s["route"] != route:
                    continue
                e = s["experiment"]
                a = samples[e + "__" + route]
                np.testing.assert_equal(len(a), manifest["samples"])
                np.testing.assert_allclose(
                    [s["p05"], s["p50"], s["p95"]], np.percentile(a, [5, 50, 95])
                )
                stats[e] = {
                    **s,
                    "cv": float(a.std() / a.mean()) if e != "E0" else 0,
                    "bins": distribution(a),
                    "box": np.percentile(a, [0, 25, 50, 75, 100]).tolist(),
                }
            np.testing.assert_allclose(total, stats["E0"]["mean"])
            np.testing.assert_allclose(sum(coverage.values()), 1)
            drivers, v = contribution(params, weights)
            uq = result["variance"][route]
            np.testing.assert_allclose(
                [sum(drivers.values()), sum(uq["shares"].values()), v], [1, 1, uq["std"] ** 2]
            )
            rows.append(
                dict(
                    route=route,
                    stats=stats,
                    cost=cost,
                    coverage=coverage,
                    shares=uq["shares"],
                    drivers=drivers,
                    params=params,
                )
            )
    return dict(
        **job,
        rows=rows,
        pairs={p["experiment"]: p for p in result["paired"]},
        max_error=result["max_abs_error"],
    )


def publish(data):
    DBPATH.parent.mkdir(exist_ok=True)
    temp = DBPATH.with_suffix(".tmp")
    if temp.exists():
        temp.unlink()
    encode = lambda x: json.dumps(x, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    with closing(sqlite3.connect(temp)) as db, db:
        db.executescript((HERE / "schema.sql").read_text())
        db.execute(
            "INSERT INTO batch_runs VALUES(?,?,?,?)",
            (
                data["tag"],
                data["case"],
                data["year"],
                encode({k: v for k, v in data.items() if k != "regions"}),
            ),
        )
        for r in data["regions"]:
            code = r["id"]
            db.execute(
                "INSERT INTO regions VALUES(?,?,?,?,?)",
                (code, r["name"], r["status"], r["reason"], encode(r)),
            )
            if not r["rows"]:
                continue
            db.execute("INSERT INTO sample_files VALUES(?,?)", (code, "samples/" + code + ".npz"))
            for e, p in r["pairs"].items():
                db.execute(
                    "INSERT INTO technology_comparisons VALUES(?,?,?,?,?,?,?)",
                    (code, e, p["probability"], p["p05"], p["p50"], p["p95"], p["ties"]),
                )
            for x in r["rows"]:
                for e, t in x["stats"].items():
                    db.execute(
                        "INSERT INTO scenario_results VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (
                            code,
                            x["route"],
                            e,
                            *(t[k] for k in ("mean", "std", "cv", "p05", "p50", "p95", "n")),
                        ),
                    )
                for group in ("cost", "shares", "drivers", "coverage"):
                    db.executemany(
                        "INSERT INTO metrics VALUES(?,?,?,?,?)",
                        [(code, x["route"], group, k, v) for k, v in x[group].items()],
                    )
                for p in x["params"]:
                    db.execute(
                        "INSERT INTO parameter_sources VALUES(?,?,?,?,?,?)",
                        (code, x["route"], p["key"], p["match"], p["value"], encode(p)),
                    )
        if db.execute("pragma integrity_check").fetchone()[0] != "ok":
            raise ValueError("Broken DB")
    temp.replace(DBPATH)


def flag_constant_pools(data):
    """A repeated quote has no information about regional prediction errors."""
    pools = data["proxy_pool"]["pools"]
    for pool in pools.values():
        pool["distinct_prices"] = len(set(v[1] for v in pool["prices"].values()))
    for r in data["regions"]:
        for row in r["rows"]:
            for p in row["params"]:
                key = r["id"][:2] + "/" + str(p.get("commodity"))
                if key not in pools or pools[key]["distinct_prices"] != 1:
                    continue
                p["reason"] += "。候选价完全相同，无法校准区域误差，保留系谱 UQ"
                for record in (p.get("proxy"), r["settings"]["proxies"].get(p["commodity"])):
                    if record and record["method"] in ("median", "donor"):
                        record["calibration"] = {
                            "status": "constant",
                            "n": record["calibration"]["n"],
                        }


def collect():
    m = read(TARGET / "manifest.json")
    if (
        m["year"] != YEAR
        or m["inputs"] != fingerprint()
        or any(j["status"] not in CLASSES for j in m["regions"])
    ):
        raise ValueError("Stale inputs. Rerun batch.py")
    regions = [
        extract(j, m) if j["status"] != "missing" else dict(**j, rows=[], pairs={})
        for j in m["regions"]
    ]
    counts = {c: sum(r["status"] == c for r in regions) for c in CLASSES}
    data = dict(
        **{
            k: m[k]
            for k in (
                "tag",
                "case",
                "year",
                "samples",
                "seed",
                "baseline",
                "experiments",
                "proxy_pool",
            )
        },
        labels=LABELS,
        counts=counts,
        regions=regions,
        gaps=read(CASE / "comparison.json")["coverage_gaps"],
    )
    if ANNUAL:
        flag_constant_pools(data)
        publish_proxies(data)
    publish(data)
    (TARGET / "data/dashboard_data.json").write_text(
        json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    )
    count = sum(len(r["rows"]) for r in regions)
    val = dict(
        counts=counts,
        lcop_samples=count * len(m["experiments"]) * m["samples"],
        routes=count,
        max_error=max(r.get("max_error", 0) for r in regions),
        regression=[
            r
            for r in ("CN-JS", "EU-DEU")
            if YEAR == 2024
            and (ROOT / "outputs/scenario-uq/D01" / (r + "_2024") / "results.json").exists()
        ],
    )
    save(TARGET / "validation.json", val)
    print(val)
    save(
        TARGET / "batch_summary.json",
        [
            dict(
                region=r["id"],
                name=r["name"],
                status=r["status"],
                reason=r["reason"],
                metrics=[
                    {k: v for k, v in x["stats"]["E4"].items() if k not in ("box", "bins")}
                    for x in r["rows"]
                ],
            )
            for r in regions
        ],
    )
    return data


if __name__ == "__main__":
    collect()
