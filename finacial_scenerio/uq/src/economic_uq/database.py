import csv
import json
import sqlite3
from pathlib import Path
from collections import Counter
import yaml
from .importers import (
    CN,
    EU,
    AUX,
    HOME,
    digest,
    read,
    encode,
)
from .calibration import calibrate
from .uncertainty import evaluate


def dump(path, value):
    path.write_text(
        json.dumps(
            value,
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )
        + "\n",
        encoding="utf8",
    )


def inputs():
    return {
        p.name: digest(p)
        for p in (
            CN,
            EU,
            AUX,
            *sorted((HOME / "config").glob("*.yaml")),
        )
    }


def insert(db, table, *values):
    db.execute(
        f"INSERT INTO {table} VALUES ({','.join('?'*len(values))})",
        values,
    )


def build(root):
    hashes = inputs()
    cfg = {
        p.stem: yaml.safe_load(p.read_text(encoding="utf8"))
        for p in sorted((HOME / "config").glob("*.yaml"))
    }
    rules = cfg["distribution_rules"]
    if rules["mode"] not in (
        "prior",
        "calibrated",
        "hybrid",
    ):
        raise ValueError(rules)
    scenarios, prices = read(cfg["commodity_mapping"])
    models, residuals = calibrate(prices, cfg["calibration_models"])
    if rules["mode"] == "prior":
        for model in models.values():
            model["used"] = False
    summary = dict(
        files=hashes,
        config=cfg,
        regions=len({r for r, y in scenarios}),
        scenarios=len(scenarios),
        prices=len(prices),
        sources=Counter(p["source_type"] for p in prices),
        status=Counter(),
    )
    dbfile = root / "database/economic_scenarios.sqlite"
    db = sqlite3.connect(dbfile)
    try:
        db.executescript(Path(__file__).with_name("schema.sql").read_text())
        for region, name in sorted({(k[0], v[0]) for k, v in scenarios.items()}):
            insert(db, "regions", region, name, region[:2])
        for k, v in sorted(scenarios.items()):
            insert(db, "scenarios", *k, *v[1:])
        for item, name in sorted({(p["commodity_id"], p["commodity_name"]) for p in prices}):
            insert(db, "commodities", item, name)
        for k, m in models.items():
            insert(db, "calibration_models", k, *m.values())
            for row in residuals[k]:
                insert(db, "validation_results", k, *row)
        for p in prices:
            pid = p["price_id"]
            insert(
                db,
                "data_sources",
                pid,
                p["workbook"],
                p["sheet"],
                p["cell"],
                hashes[p["workbook"]],
                encode(p["raw"]),
            )
            insert(
                db,
                "economic_prices",
                pid,
                *(
                    p[k]
                    for k in "region_id year commodity_id source_type variant value currency unit".split()
                ),
                pid,
            )
            quality, parts, dist = evaluate(p, cfg, models)
            insert(db, "data_quality", pid, *quality)
            insert(
                db,
                "price_uncertainty",
                pid,
                *dist,
                None,
                None,
            )
            summary["status"][dist[2]] += 1
            for part in parts:
                insert(db, "uncertainty_components", pid, *part)
        insert(
            db,
            "database_metadata",
            "manifest",
            encode(summary),
        )
        db.commit()
        if (
            db.execute("PRAGMA integrity_check").fetchone() != ("ok",)
            or db.execute("PRAGMA foreign_key_check").fetchone()
        ):
            raise ValueError("SQLite integrity check failed")
        if db.execute("SELECT count(*) FROM prices").fetchone()[0] != len(prices):
            raise ValueError("Lost joins")
        for name, prefix in [
            ("temporal", "months/"),
            ("spatial", "province/"),
            ("tariff", "IG/"),
        ]:
            with (root / f"calibration/{name}_residuals.csv").open(
                "w", encoding="utf-8-sig", newline=""
            ) as f:
                w = csv.writer(f)
                w.writerow(
                    [
                        "model",
                        "area",
                        "actual",
                        "predicted",
                        "log_error",
                    ]
                )
                w.writerows(
                    db.execute(
                        "SELECT * FROM validation_results WHERE model LIKE ? ORDER BY model,area",
                        (prefix + "%",),
                    )
                )
        dump(
            root / "calibration/validation_results.json",
            models,
        )
        reports(root, summary, models, db)
    finally:
        db.close()
    if inputs() != hashes:
        raise RuntimeError("Source changed during build")
    summary["database_sha256"] = digest(dbfile)
    dump(root / "database/manifest.json", summary)
    return summary


def reports(root, summary, models, db):
    path = root / "reports"
    lines = [
        "# 经济数据质量",
        "",
        f"纳入 {summary['regions']} 个地区、{summary['scenarios']} 个地区年度组合、{summary['prices']} 条可用价格。空白报价没有填零。",
        "",
        "| 来源 | 记录 | 包含未定维度 | 混合赋值 |",
        "|---|---:|---:|---:|",
    ]
    for row in db.execute(
        "SELECT source_type,count(*),sum(unknown<>''),sum(calibration_status='hybrid') FROM prices GROUP BY 1"
    ):
        lines.append("| " + " | ".join(map(str, row)) + " |")
    lines += [
        "",
        "中国化学品基准取 H 列平均价。全国代理的标签提及中位数，J 列中位数和 H 列分别保存在原始记录里。",
    ]
    for label, expr in [
        (
            "全国代理均值与中位数不同",
            "value<>json_extract(raw_json,'$.中位价') AND source_type='national'",
        ),
        ("单供应商记录", "json_extract(raw_json,'$.锚点供应商数')=1"),
        (
            "最高最低相同",
            "json_extract(raw_json,'$.最低价')=json_extract(raw_json,'$.最高价')",
        ),
    ]:
        n = db.execute(
            "SELECT count(*) FROM prices JOIN data_sources USING(source_id) WHERE " + expr
        ).fetchone()[0]
        lines.append(f"- {label}共 {n} 条。")
    lines += [
        "",
        "重复年份和共同锚点不能视为独立样本。最高最低相同不能证明价格固定。原始报价分布及实际采购条件尚未核实。",
    ]
    (path / "data_quality_report.md").write_text("\n".join(lines) + "\n")
    lines = [
        "# 边际价格分布",
        "",
        f"模式为 {summary['config']['distribution_rules']['mode']}。各状态数量为 {dict(summary['status'])}。",
        "",
        "| 矩阵 | 数量 | 最小 CV | 平均 CV | 最大 CV |",
        "|---|---:|---:|---:|---:|",
    ]
    for m, n, *cv in db.execute(
        "SELECT matrix,count(*),min(cv),avg(cv),max(cv) FROM prices GROUP BY matrix"
    ):
        lines.append(
            f"| {m} | {n} | "
            + " | ".join("未量化" if x is None else f"{x:.2%}" for x in cv)
            + " |"
        )
    lines += [
        "",
        "CV 汇总按记录等权。P5–P95 为给定分布的中央区间。先验未经独立校准，混合结果也含先验。未知维度不计入方差，实际采购规格与工厂负荷需另核实。",
    ]
    (path / "uncertainty_report.md").write_text("\n".join(lines) + "\n")
    lines = [
        "# 补价验证",
        "",
        "地区留一使用当前报价锚点，每省仅一次。电价遮蔽只使用全年完整的 2024 序列。欧洲 IF 到 IG 仅用于诊断，不改变库价。地区间存在相似性，档位也可能共用供应来源。",
        "",
        "| 方法 | 样本 | 地区 | 绝对百分误差中位数 | MAPE | 平均对数误差 | 对数 RMSE | 启用 |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    for k, m in models.items():
        lines.append(
            f"| {k} | {m['n']} | {m['areas']} | {m['mdape']:.2%} | {m['mape']:.2%} | {m['log_bias']:.4f} | {m['rmse_log']:.4f} | {'是' if m['used'] else '否'} |"
        )
    lines += [
        "",
        "中国 PPI 缺少独立历史验证集。欧洲指数表的回测汇总保留在来源中，未当作对数标准差。样本门槛是可修改的探索性设置，未检验所有价格的区间覆盖率。",
    ]
    (path / "validation_report.md").write_text("\n".join(lines) + "\n")
