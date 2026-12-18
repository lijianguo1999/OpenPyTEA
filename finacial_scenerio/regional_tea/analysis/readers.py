import json
import sqlite3
from collections import Counter
from contextlib import closing
import numpy as np
from .. import ROOT, HOME
from ..engine import Draws
from .costs import breakdown, waterfall
from .attribution import calculate
from .distributions import extract


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def legacy(year=None):
    db = (
        HOME.parent
        / "result_analysis/database"
        / ("lcop_results" + (f"_{year}" if year else "") + ".sqlite")
    )
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        d = json.loads(conn.execute("select metadata from batch_runs").fetchone()[0])
        d["regions"] = [
            json.loads(r[0]) for r in conn.execute("select payload from regions order by id")
        ]
    ids = ["GAP", "Electrolysis"]
    for r in d["regions"]:
        r["comparisons"] = [dict(a=ids[0], b=ids[1], stats=r["pairs"])] if r["rows"] else []
        for x in r["rows"]:
            x["status"] = r["status"]
            x["attribution"] = {"method": "解析 Shapley"}
            x["waterfall"] = dict(
                base=d["baseline"][ids.index(x["route"])],
                changes={
                    m["key"]: x["cost"][m["key"]] * (1 - m["original"] / m["value"])
                    for m in x["params"]
                },
            )
    d.update(
        paper="D01",
        name="CO₂ 转化制 CO",
        run=d["tag"],
        source="annual" if year else "demo",
        grade="B",
        rank=True,
        paired=True,
        unit="USD/t CO",
        notes=["原年度分组与证据口径。投产后生产 20 年，折现率 10%。"],
        routes=[
            dict(id=k, name=v, product="CO_kg", annual_t=34000)
            for k, v in zip(ids, ["GAP 等离子体", "低温电解"])
        ],
    )
    return d


def classify(params, rank):
    priced = [v for v in params if v.get("audit")]
    if not rank or not priced or any(v.get("warning") for v in params):
        return "exploratory"
    return "proxy" if any(v["match"] != "A1" for v in priced) else "primary"


def regional(folder):
    d = read(folder / "results.json")
    p = d["profile"]
    if (d["run"], str(d["year"]), p["paper"]) != (
        folder.name,
        folder.parent.name,
        folder.parent.parent.name,
    ):
        raise ValueError("运行标识不一致")
    routes = p["routes"]
    localized = any(v["commodity"] for r in routes for v in r["items"])
    rank = bool(p["comparable"] and p["grade"] != "C" and localized)
    paired = rank and len(routes) > 1 and len({t["product"].rsplit("_", 1)[0] for t in routes}) == 1
    labels = dict(fixed_capital="折现资本", working_capital="营运资金净额", fixed_opex="固定费用", shared="共享因子")
    regions = []
    for r in d["regions"]:
        key = r["id"]
        entries = read(folder / key / "project.json")["plants"]
        with np.load(folder / key / "samples.npz", allow_pickle=False) as archive:
            stats, pairs, winners, arrays = extract(r, archive, d["samples"], paired)
        draws = Draws(key if localized else "paper_only", d["year"], d["samples"], d["seed"])
        rows = []
        for entry, t, row in zip(entries, routes, r["routes"], strict=True):
            k = t["id"]
            if k != row["id"]:
                raise ValueError("路线顺序不匹配")
            cost, coverage, w = breakdown(entry, t, row)
            if "lcop_floor" in cost:
                labels["lcop_floor"] = "成本零下限调整"
            params = row["mapping"]
            for m, item in zip(params, t["items"], strict=True):
                if m["key"] != item["key"]:
                    raise ValueError("参数顺序不一致")
                labels.setdefault(m["key"], m["key"])
                m.update(
                    original=item["value"],
                    original_unit=item["unit"],
                    origin=item["source"],
                    paper_reason=item["reason"],
                )
            v = calculate(entry, params, cost, draws, arrays[k])
            rows.append(
                dict(
                    route=k,
                    status=classify(params, rank),
                    cost=cost,
                    coverage=coverage,
                    waterfall=waterfall(t, cost, w, params),
                    params=params,
                    stats=stats[k],
                    **v,
                )
            )
        regions.append(
            dict(
                id=key,
                name=r["name"],
                rows=rows,
                status=rows[0]["status"],
                reason="",
                comparisons=pairs,
                winners=winners,
            )
        )
    counts = Counter(r["status"] for r in regions)
    return dict(
        paper=p["paper"],
        name=p["name"],
        run=d["run"],
        source="regional",
        inputs=p["hashes"],
        normalization_version=p.get("normalization_version"),
        publication=p.get("publication"),
        database=d["db_hash"],
        year=d["year"],
        samples=d["samples"],
        seed=d["seed"],
        grade=p["grade"],
        rank=rank,
        paired=paired,
        routes=routes,
        labels=labels,
        regions=regions,
        counts=counts,
        notes=p["notes"] + [p["assessment"]],
        gaps=p["gaps"],
        unit="USD/t "
        + (
            routes[0]["product"].rsplit("_", 1)[0]
            if len({t["product"].rsplit("_", 1)[0] for t in routes}) == 1
            else "主产品"
        ),
    )
