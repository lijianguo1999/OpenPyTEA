"""Export one immutable analysis. No prices or Monte Carlo results are recomputed."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import json, hashlib, subprocess, html
from .. import ROOT, OUT
from ...result_analysis.export_reports import export as workbooks


def report(d, folder):
    unit = d["unit"]
    lines = [
        f"# {d['paper']} {d['year']} 年区域生产成本分析",
        "",
        d["name"],
        "",
        f"共 {len(d['regions'])} 个地区、{len(d['routes'])} 条路线。每组 {d['samples']:,} 次模拟，种子 {d['seed']}。证据等级 {d['grade']}。税前 {unit}。",
        "",
        *d["notes"],
        "",
        "允许在本批次内按路线查看地区排名。" if d["rank"] else "仅供筛选和核查，不能据此排名。",
        "",
        "![各地区 E4 模拟区间](regions.svg)",
        "",
        f"运行记录 `{d['run']}`。分析记录 `{d['analysis_id']}`。",
        "",
    ]
    if not d["paired"]:
        lines.extend(["本次结果不提供路线胜率。", ""])
    for t in d["routes"]:
        rows = [(r, next(x for x in r["rows"] if x["route"] == t["id"])) for r in d["regions"]]
        lines.extend(
            [
                f"## {t['id']} {t['name']}",
                "",
                t["boundary"],
                "",
                f"年产 {t['annual_t']:,.2f} t 。成本按 {unit} 计。",
                "",
                "|地区|E0|E4 P5|P50|P95|当地直接|方差分解|需复核报价|",
                "|---|---:|---:|---:|---:|---:|---|---|",
            ]
        )
        for r, x in rows:
            s = x["stats"]["E4"]
            alert = "、".join(m["key"] for m in x["params"] if m.get("warning"))
            cover = f"{x['coverage']['local']:.1%}" if x["coverage"] else "无分母"
            lines.append(
                f"|{r['name']}|{x['stats']['E0']['mean']:,.2f}|{s['p05']:,.2f}|{s['p50']:,.2f}|{s['p95']:,.2f}|{cover}|{x['attribution']['method']}|{alert}|"
            )
        lines.append("")
    if d["paired"]:
        lines += ["## 同地区路线比较", "", "|地区|A|B|A 更低|平局|B − A 中位差|", "|---|---|---|---:|---:|---:|"]
        for r in d["regions"]:
            for pair in r["comparisons"]:
                s = pair["stats"]["E4"]
                lines.append(
                    f"|{r['name']}|{pair['a']}|{pair['b']}|{s['probability']:.2%}|{s['ties']/s['n']:.2%}|{s['p50']:.2f}|"
                )
    lines += ["", "## 原始证据缺口", "", *["- " + str(v) for v in d["gaps"]]]
    (folder / "report.md").write_text("\n".join(lines), encoding="utf8")
    (folder / "methodology.md").write_text(
        f"""# {d['paper']} {d['year']} 年计算说明

按原项目时序折现，资本、固定费用、变动投入和追加投资扣除副产销售收入，除以同期折现主产品产量。引擎将负成本截为零。技术消耗固定。覆盖率分母为抵扣前已建模正成本，未量化费用不进分母或模拟区间。

E0 为确定值。E1、E2、E3 分别开启经济库、论文、迁移与代理误差。E4 同时开启。先核对样本回放，再按独立基础因子分别计算来源与参数 Shapley 方差贡献。同源因子共用扰动。含副产抵扣时用条件抽样处理零下限，默认 16 次独立重复，每次 1024 对样本。标准误超过 3 个百分点或有负贡献时不发布。各路线估计误差、因子及溯源见分析数据。

路线差为同一地区、同一实验、同序号样本的 B 减 A。平局单列。多路线最低概率按并列数均分。不同年度独立计算。

{chr(10).join(d['notes'])}
""",
        encoding="utf8",
    )
    # Give each route its own scale so differently sized products remain readable.
    width = 180 + 320 * len(d["routes"])
    height = 94 + len(d["regions"]) * 26
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" font-family="sans-serif" font-size="14" fill="#184159">',
        '<rect width="100%" height="100%" fill="white"/>',
        f'<text x="16" y="24">{html.escape(d["paper"])} · {d["year"]} · E4 {html.escape(unit)} · P5 — ● P50 — P95</text>',
    ]
    for j, r in enumerate(d["regions"]):
        y = 87 + j * 26
        if j % 2 == 0:
            svg.append(f'<rect x="0" y="{y-18}" width="100%" height="26" fill="#eff6f8"/>')
        svg.append(f'<text x="16" y="{y}">{html.escape(r["name"])}</text>')
    for i, t in enumerate(d["routes"]):
        x = 178 + i * 320
        rows = [
            next(v for v in r["rows"] if v["route"] == t["id"])["stats"]["E4"] for r in d["regions"]
        ]
        low = min(s["p05"] for s in rows)
        high = max(s["p95"] for s in rows)
        svg.append(f'<text x="{x}" y="54">{html.escape(t["id"])}　{low:,.1f} 至 {high:,.1f}</text>')
        for j, s in enumerate(rows):
            y = 82 + j * 26
            a, b, c = [x + 190 * (s[k] - low) / (high - low or 1) for k in ("p05", "p50", "p95")]
            svg.append(
                f'<path d="M{a} {y} H{c}" stroke="#62b6b0" stroke-width="4"/><circle cx="{b}" cy="{y}" r="4" fill="#00685f"/><text x="{x+204}" y="{y+5}">{s["p50"]:,.2f}</text>'
            )
    (folder / "regions.svg").write_text("".join(svg) + "</svg>", encoding="utf8")


def build(d, folder):
    folder = folder.resolve()
    (folder / "data").mkdir()
    (folder / "data/dashboard_data.json").write_text(
        json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf8"
    )
    report(d, folder)
    runtime = Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies"
    tools = sorted(
        (Path.home() / ".codex/plugins/cache/openai-primary-runtime/spreadsheets").glob(
            "*/skills/spreadsheets/container_tools"
        )
    )
    if not tools or not runtime.is_dir():
        raise RuntimeError("Excel 导出需要本机 Codex 表格工具和本地运行环境。可安装后单独重试导出。")
    workbooks(runtime, tools[-1], folder / "excel")
    return package(d, folder)


def package(d, folder):
    subprocess.run(
        ["node", "build-dashboard.mjs", str(folder)], cwd=ROOT / "frontend-paper", check=True
    )
    raw = OUT / d["paper"] / str(d["year"]) / d["run"]
    files = [
        folder / f for f in ["report.md", "methodology.md", "dashboard.html", "regions.svg"]
    ] + list((folder / "excel").glob("*.xlsx"))
    if len(files) != 8:
        raise ValueError("工作簿不完整")
    archive = folder / f"{d['paper']}-{d['year']}-{d['analysis_id']}.zip"
    manifest = {}
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as z:
        for path in [
            *files,
            folder / "data/dashboard_data.json",
            raw / "summary.csv",
            raw / "economic_profile.json",
            raw / "scenario_profile.json",
        ]:
            name = path.name
            manifest[name] = hashlib.sha256(path.read_bytes()).hexdigest()
            z.write(path, name)
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
    with ZipFile(archive) as z:
        if z.testzip():
            raise ValueError("压缩包校验失败")
    return dict({p.stem: p for p in files}, archive=archive)
