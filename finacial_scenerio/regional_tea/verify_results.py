"""Check published full-region runs against samples and produce a single-year index."""
import argparse
import csv
import hashlib
import sqlite3
from pathlib import Path
from contextlib import closing
from collections import defaultdict

import numpy as np
from . import OUT, DB
from .profile import case_paths
from .run import latest, prepare, region_names, read
from .economics import economic_profile
from .engine import EXPERIMENTS


def check(condition, message):
    if not condition:
        raise ValueError(message)


def scores(db, uid):
    return {
        (r, t, e): (m, l, c, h)
        for r, t, e, m, l, c, h in db.execute(
            "SELECT region,route,experiment,mean,p05,p50,p95 FROM results WHERE run=?", (uid,)
        )
    }


def verify(db, case, year, names, digest, run=None):
    paper = case.name
    if run:
        check(
            db.execute(
                "SELECT 1 FROM runs WHERE id=? AND paper=? AND year=?", (run, paper, year)
            ).fetchone(),
            "指定运行不属于论文及年份",
        )
        d = read(OUT / paper / str(year) / run / "results.json")
        check(d["run"] == run, "运行 ID 不匹配")
    else:
        d = latest(paper, year, True)
    check(d, paper + " 无全地区结果")
    uid = d["run"]
    root = OUT / paper / str(year) / uid
    p = d["profile"]
    current = prepare(case)[1]
    check(
        d["db_hash"] == digest
        and p["ready"]
        and current["ready"]
        and p.get("normalization_version") == current.get("normalization_version")
        and economic_profile(p) == economic_profile(current)
        and all(
            p.get(k) == current.get(k) for k in ("hashes", "advice_hash", "grade", "comparable")
        ),
        paper + " 需更新计算",
    )
    check(
        read(root / "scenario_profile.json") == p
        and read(root / "economic_profile.json") == economic_profile(p)
        and (root / "report.md").is_file(),
        paper + " 缺少或不一致的适配文件",
    )
    check(
        db.execute("SELECT paper,year,samples,seed FROM runs WHERE id=?", (uid,)).fetchone()
        == (paper, year, d["samples"], d["seed"]),
        paper + " 运行记录不匹配",
    )
    values = scores(db, uid)
    ids = [route["id"] for route in p["routes"]]
    combos = {(r, t, e) for r in names for t in ids for e in EXPERIMENTS}
    check(
        values.keys() == combos
        and len(d["regions"]) == len(names)
        and {r["id"] for r in d["regions"]} == names.keys(),
        paper + " 不完整",
    )
    with open(root / "summary.csv", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    check(len(rows) == len(combos), paper + " CSV 行数有误")
    for x in rows:
        key = x["region"], x["route"], x["experiment"]
        combos.remove(key)
        check(
            x["run"] == uid
            and x["grade"] == p["grade"]
            and values[key] == tuple(float(x[k]) for k in ("mean_USD_t", "p05", "p50", "p95")),
            paper + " CSV 不一致",
        )
    flags = defaultdict(dict)
    for r in d["regions"]:
        reg = r["id"]
        check([v["id"] for v in r["routes"]] == ids and r["name"] == names[reg], paper + reg)
        if len(ids) > 1 and p["comparable"]:
            check(
                abs(sum(r["cheapest"].values()) - 1) < 1e-8
                and len(r["pairs"]) == len(ids) * (len(ids) - 1) // 2,
                paper + reg + " 路线比较错误",
            )
        else:
            check("pairs" not in r and "cheapest" not in r, paper + reg + " 出现未授权的路线比较")
        check(
            (root / reg / "project.json").is_file()
            and read(root / reg / "mapping.json") == [v for t in r["routes"] for v in t["mapping"]],
            paper + reg + " 映射记录不一致",
        )
        with np.load(root / reg / "samples.npz") as arr:
            for route in r["routes"]:
                t = route["id"]
                for exp in EXPERIMENTS:
                    stat = route["stats"][exp]
                    v = arr[exp + "__" + t]
                    check(
                        v.shape == (d["samples"],) and np.isfinite(v).all(), paper + reg + t + exp
                    )
                    want = values[reg, t, exp]
                    np.testing.assert_allclose(
                        want, [v.mean(), *np.percentile(v, [5, 50, 95])], rtol=1e-10
                    )
                    np.testing.assert_allclose(
                        want, [stat[k] for k in ("mean", "p05", "p50", "p95")], rtol=1e-10
                    )
                for v in route["mapping"]:
                    if v.get("warning"):
                        flags[v["key"]][reg] = v["value"]
    rel = root.relative_to(OUT)
    lines = [
        f'## {paper} · {p["name"]}',
        "",
        f'证据等级 {p["grade"]}，{len(ids)} 条路线，原始缺口 {len(p["gaps"])} 项。{p["assessment"]}。每组 {d["samples"]:,} 次，种子 {d["seed"]}。',
        "",
        f"[报告]({rel}/report.md) · [经济参数]({rel}/economic_profile.json) · [CSV]({rel}/summary.csv) · [结果 JSON]({rel}/results.json)",
        "",
        *p["notes"],
        "",
        "|路线|江苏 P50 [P05, P95]|德国 P50 [P05, P95]|不同 E0 值数量（按美分）|",
        "|---|---:|---:|---:|",
    ]
    for t in ids:

        def cell(reg):
            _, l, c, h = values[reg, t, "E4"]
            return f"{c:,.2f} [{l:,.2f}, {h:,.2f}]"

        distinct = len({round(values[r, t, "E0"][0], 2) for r in names})
        lines.append(f'|{t}|{cell("CN-JS")}|{cell("EU-DEU")}|{distinct}|')
    lines.append("")
    for key, regions in flags.items():
        lines.extend(
            [
                f"需核查 {key} 的 {len(regions)} 个地区报价（USD/kg），同一地区合并展示。",
                "",
                "、".join(
                    f"{names[k]} {v:.3f}" for k, v in sorted(regions.items(), key=lambda x: -x[1])
                )
                + "。",
                "",
            ]
        )
    print(paper, uid, p["grade"], len(values), {k: len(v) for k, v in flags.items()}, flush=True)
    return lines, len(ids)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, default=2024)
    parser.add_argument("papers", nargs="*")
    parser.add_argument("--run", help="核对指定论文的全地区运行 ID")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.run and len(args.papers) != 1:
        parser.error("--run 需要指定一篇论文")
    names = region_names(args.year)
    digest = hashlib.sha256(DB.read_bytes()).hexdigest()
    paths = case_paths()
    papers = args.papers or sorted(paths)
    check(
        papers and len(set(papers)) == len(papers) and set(papers) <= paths.keys(),
        "请指定有效且不重复的论文 ID",
    )
    sections = []
    routes = 0
    with closing(sqlite3.connect((OUT / "results.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        check(db.execute("pragma integrity_check").fetchall() == [("ok",)], "SQLite 校验失败")
        for paper in papers:
            lines, count = verify(db, paths[paper], args.year, names, digest, args.run)
            sections.extend(lines)
            routes += count
    lines = [
        f"# {args.year} 年地区 LCOP 验证与结果索引",
        "",
        f"{len(papers)} 篇论文，{routes} 条路线，{len(names)} 个地区，共 {routes*len(names):,} 个路线与地区组合。已核对 E0 至 E4 的原始样本、SQLite、CSV 及 JSON 统计值。",
        "",
        "以税前 USD/t 主产品计，表中为 E4 中位数和 90% 模拟区间。各篇产品及成本边界不同，请分开阅读。E0 是确定值，E0 相同的地区仅凭抽样分位数差异无法判断选址优劣。",
        "",
        "A 级已核对主要费用，B 级是条件估算，C 级只覆盖已建模成本。区间不含缺失费用。对外购氢气、甲醇、环氧乙烷单价，若与论文迁移价的比值超出 0.2 至 5，则列出原报价供复核，不做截断。",
        "",
        "[方法与适用边界](../../finacial_scenerio/regional_tea/README.md)",
        "",
        *sections,
    ]
    output = args.output or OUT / f"{args.year}年地区LCOP验证与结果索引.md"
    output.write_text("\n".join(lines), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
