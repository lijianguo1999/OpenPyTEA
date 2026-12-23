"""Persist immutable completed runs and index per-route summaries in SQLite."""
from contextlib import closing
import csv
import hashlib
import json
import sqlite3
import uuid
import numpy as np
from . import DB, OUT, PILOT
from .profile import load
from .economics import economic_profile
from .advisor import review
from .engine import catalog, simulate, factors
from economic_uq import EconomicDatabase
from paper_uq import save, read


def region_names(year):
    with EconomicDatabase(DB) as db:
        return dict(
            db.db.execute(
                "SELECT region_id,name FROM scenarios JOIN regions USING(region_id) WHERE year=? ORDER BY region_id",
                (year,),
            )
        )


def prepare(case, online=False):
    project, profile = load(case)
    review(profile, online)
    return project, profile


def render(data):
    p = data["profile"]
    lines = [
        f"# {p['paper']} · {data['year']} 年地区 LCOP",
        "",
        p["name"],
        f"证据等级 {p['grade']}。区间仅覆盖已建模费用。",
        "",
        f"税前 USD/t 主产品。每组 {data['samples']:,} 次，种子 {data['seed']}。{p['assessment']}。原始缺口 {len(p['gaps'])} 项。",
        "区间是给定假设下的 P05–P95，技术性能固定，仅在同年、同篇、可比边界下比较。",
        "",
        *["> " + text + "\n" for text in p.get("notes", [])],
        "## 原始模型",
        "",
    ]
    for r in p["routes"]:
        f = r["factors"]
        base = str(r["year"]) + (" 年代理" if r["year_info"]["base"]["is_proxy"] else " 年")
        eq_years = "、".join(
            f"{eq['name']} {eq['effective_year']}" + ("（代理）" if eq["is_proxy"] else "")
            for eq in r["year_info"]["equipment"]
        )
        power_text = (
            f"年购电 {r['power_mwh']:,.1f} MWh，欧洲目标档 {r['band']}。" if r["power_mwh"] else "未单列电力，无法分档。"
        )
        lines += [
            f"### {r['id']} · {r['name']}",
            "",
            r["boundary"],
            "",
            f"{base}基准 {r['base']:.3f} {r['currency']}/t，主产品 {r['product']}，年产 {r['annual_t']:,.1f} t。{power_text}",
            f"设备报价年为 {eq_years}。分设备换汇后按 CEPCI 迁移一次。资本覆盖金额默认乘数 {f['cepci']:.6f}，运行费用默认按 {f['operating_year']} 年计，乘数 {f['cpi']:.6f}。",
            "",
        ]
    lines += [
        "## 情景结果",
        "",
        "|地区|路线|E0|E4 均值|P05|P50|P95|电力依据|",
        "|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for reg in data["regions"]:
        for route in reg["routes"]:
            s = route["stats"]["E4"]
            power = next(
                (v for v in route["mapping"] if v.get("commodity") == "electricity"),
                {},
            )
            lines.append(
                f"|{reg['name']}|{route['id']}|{route['stats']['E0']['mean']:.2f}|{s['mean']:.2f}|{s['p05']:.2f}|{s['p50']:.2f}|{s['p95']:.2f}|{power.get('match','')} {power.get('reason','')}|"
            )
    for reg in data["regions"]:
        lines += ["", f"## {reg['name']}", ""]
        for pair in reg.get("pairs", []):
            lines.append(
                f"{pair['a']} 低于 {pair['b']} 的概率为 {pair['lower']:.2%}，平局 {pair['tie']:.2%}。后者减前者的中位差为 {pair['difference']['p50']:.2f} USD/t。"
            )
        for route in reg["routes"]:
            lines += [
                "",
                f"### {route['id']}",
                "",
                "|参数|来源|情景值|单位|与 E4 成本的相关系数|依据|",
                "|---|---|---:|---|---:|---|",
            ]
            for row in route["mapping"]:
                info = row["year_info"]
                year_note = (
                    ""
                    if "audit" in row or row["key"].startswith("fixed_") or row.get("price_mode") == "fixed"
                    else (
                        f" 采用 {info['effective_year']} 年" + ("代理。" if info["is_proxy"] else "价格。")
                    )
                )
                lines.append(
                    f"|{row['key']}|{row['match']}|{row['value']:.7g}|{row['unit']}|{row['correlation'] or 0:.3f}|{row['reason']}{year_note}|"
                )
    lines += [
        "",
        "## 解读限制",
        "",
        "A1 为当地匹配，A2 为规格或档位代理，B1 为地区代理，C 为论文迁移。中国假定两部制 110 kV，地区建厂系数为 1。欧洲 CO₂ 同价不能反映地区差异。用电分档按稳态年用量。代理须复核。",
        "资本按 CEPCI，其他未匹配费用按 FRED 美国 CPI-U 近似。代理基年按发表年前一年，取该年前后两年内可用指数的对数比标准差，作为同篇共享的 E3/E4 工程假设，库价不叠加。未分配费用只随购买力调整。E0 确定性，E1 库价，E2 论文，E3 迁移与代理，E4 综合。相关系数是敏感性线索，不能相加为贡献率。",
    ]
    return "\n".join(lines) + "\n"


def publish(folder, data):
    p = data["profile"]
    save(folder / "results.json", data)
    save(folder / "scenario_profile.json", p)
    save(folder / "economic_profile.json", economic_profile(p))
    (folder / "report.md").write_text(render(data), encoding="utf-8")
    rows = [
        (
            data["run"],
            region["id"],
            route["id"],
            exp,
            stats["mean"],
            stats["p05"],
            stats["p50"],
            stats["p95"],
            p["paper"],
            data["year"],
            region["name"],
            p.get("mode") or "standard",
            len(p["gaps"]),
            p["grade"],
            sum("warning" in v for v in route["mapping"]),
        )
        for region in data["regions"]
        for route in region["routes"]
        for exp, stats in route["stats"].items()
    ]
    with (folder / "summary.csv").open("w", encoding="utf-8-sig", newline="") as file:
        w = csv.writer(file)
        w.writerow(
            [
                "run",
                "region",
                "route",
                "experiment",
                "mean_USD_t",
                "p05",
                "p50",
                "p95",
                "paper",
                "year",
                "region_name",
                "method",
                "gaps",
                "grade",
                "price_warnings",
            ]
        )
        w.writerows(rows)
    with closing(sqlite3.connect(OUT / "results.sqlite", timeout=15)) as db, db:
        db.executescript(
            """
        CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,paper TEXT, year INTEGER, samples INTEGER,seed INTEGER,created TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS results(run TEXT,region TEXT,route TEXT,experiment TEXT,mean REAL,p05 REAL,p50 REAL,p95 REAL,PRIMARY KEY(run,region,route,experiment));
        """
        )
        db.execute(
            "INSERT INTO runs(id,paper,year,samples,seed) VALUES(?,?,?,?,?)",
            (
                data["run"],
                p["paper"],
                data["year"],
                data["samples"],
                data["seed"],
            ),
        )
        db.executemany(
            "INSERT INTO results VALUES(?,?,?,?,?,?,?,?)",
            [row[:8] for row in rows],
        )


def latest(paper, year, full=False):
    if not (OUT / "results.sqlite").is_file():
        return None
    with closing(sqlite3.connect(OUT / "results.sqlite")) as db:
        row = db.execute(
            """SELECT id FROM runs WHERE paper=? AND year=? AND
            (?=0 OR (SELECT count(DISTINCT region) FROM results WHERE run=runs.id)=?)
            ORDER BY rowid DESC LIMIT 1""",
            (paper, year, int(full), len(region_names(year)) if full else 0),
        ).fetchone()
    if row:
        return read(OUT / paper / str(year) / row[0] / "results.json")


def run(
    case,
    year=2024,
    regions=PILOT,
    n=2000,
    seed=42,
    progress=lambda *args: None,
    online=False,
):
    if list(regions) == ["all"]:
        regions = list(region_names(year))
    if not (
        year in range(2021, 2025)
        and 100 <= n <= 20000
        and regions
        and len(set(regions)) == len(regions)
    ):
        raise ValueError("检查年份、样本数与地区")
    project, profile = prepare(case, online)
    if not profile["ready"]:
        raise ValueError("；".join(profile["errors"][:6]))
    for route in profile["routes"]:
        route["factors"] = factors(route, year)
    uid = uuid.uuid4().hex
    folder = OUT / profile["paper"] / str(year) / uid
    data = dict(
        run=uid,
        profile=profile,
        year=year,
        samples=n,
        seed=seed,
        regions=[],
        db_hash=hashlib.sha256(DB.read_bytes()).hexdigest(),
    )
    with EconomicDatabase(DB) as db:
        jobs = catalog(db, year)
        if set(regions) - jobs.keys():
            raise ValueError("未知地区")
        for i, reg in enumerate(regions):
            progress(i, jobs[reg]["name"])
            result, local, arrays = simulate(
                db,
                project,
                profile,
                jobs[reg],
                year,
                n,
                seed,
            )
            data["regions"].append(result)
            save(folder / reg / "project.json", local)
            save(
                folder / reg / "mapping.json",
                [v for route in result["routes"] for v in route["mapping"]],
            )
            np.savez_compressed(folder / reg / "samples.npz", **arrays)
    publish(folder, data)
    return folder
