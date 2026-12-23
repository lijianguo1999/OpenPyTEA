"""Deterministic, evidence-based regional comparisons and publication figures."""
from collect import TARGET, HERE, ROOT, CLASSES, LABELS, read
import matplotlib
from paths import YEAR, ANNUAL

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import Normalize, LinearSegmentedColormap
import numpy as np

NAMES = ["GAP", "低温电解"]
COLORS = ["#087971", "#466cb1", "#cd782e", "#8c618e", "#61ada6", "#8296af"]
LANDS = {"CN": "中国", "EU": "欧洲"}
LOOKUP = dict(local="直接匹配", proxy="代理", paper="论文", db="数据库", transfer="迁移及代理", **LABELS)
plt.rcParams.update(
    {
        "font.family": ["Noto Sans CJK JP", "DejaVu Sans"],
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.spines.left": False,
        "axes.edgecolor": "#bbc8ce",
        "text.color": "#153849",
        "font.size": 10,
        "axes.unicode_minus": False,
        "svg.hashsalt": "D01",
    }
)


def finish(fig, key):
    for ext in ["svg", "png"]:
        fig.savefig(
            TARGET / f"figures/{key}.{ext}",
            dpi=165,
            bbox_inches="tight",
            metadata={"Date": None} if ext == "svg" else None,
        )
    plt.close(fig)


def q(r, i):
    return r["rows"][i]["stats"]["E4"]


def win(r):
    return r["pairs"]["E4"]["probability"]


def charts(regions):
    groups = ["primary", "proxy"] + (["exploratory"] if ANNUAL else [])
    for land, title in LANDS.items():
        subset = [r for r in regions if r["id"].startswith(land)]
        primary = [r for r in subset if r["status"] == "primary"]
        lists = [[r for r in subset if r["status"] == g] for g in groups]
        fig, axes = plt.subplots(
            1,
            len(groups),
            figsize=(6.5 * len(groups), max(map(len, lists)) * 0.39 + 1.7),
            layout="constrained",
            sharex=True,
        )
        for ax, lst, label in zip(axes, lists, [CLASSES[g] for g in groups]):
            lst = sorted(lst, key=lambda r: q(r, 0)["p50"])
            for i, name in enumerate(NAMES):
                x = np.array([q(r, i)["p50"] for r in lst])
                err = np.abs(np.array([[q(r, i)[k] for r in lst] for k in ("p05", "p95")]) - x)
                ax.errorbar(
                    x,
                    np.arange(len(lst)) + i * 0.29,
                    xerr=err,
                    fmt="o",
                    ms=4,
                    capsize=2,
                    color=COLORS[i],
                    label=name,
                )
            ax.set(
                yticks=np.arange(len(lst)) + 0.145,
                yticklabels=[r["name"] for r in lst],
                xlabel="USD/t CO",
                title=label,
            )
            ax.invert_yaxis()
            ax.grid(axis="x", alpha=0.2)
            ax.legend(loc="lower right")
            ax.margins(y=0.09)
        fig.suptitle(f"{title} {YEAR}   /   E4 生产成本中位数及 P5–P95 区间", fontsize=15)
        finish(fig, land + "_ranking")
        geo = read(ROOT / f"frontend-paper/src/batch/maps/{land}.json")
        fig, axes = plt.subplots(1, 2, figsize=(13, 6), layout="constrained")
        cmap = LinearSegmentedColormap.from_list("cost", ["#aae5d8", "#228e8b", "#1a3356"])
        vals = [q(r, i)["p50"] for r in primary for i in [0, 1]]
        norm = Normalize(min(vals), max(vals))
        for i, ax in enumerate(axes):
            prices = {r["id"]: q(r, i)["p50"] for r in primary}
            for f in geo["features"]:
                g = f["geometry"]
                value = prices.get(f["properties"]["name"])
                for p in g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]:
                    if p:
                        ax.fill(
                            *zip(*p[0]),
                            color=cmap(norm(value)) if value else "#e0e7eb",
                            ec="white",
                            lw=0.5,
                        )
            ax.set_aspect(1.25 if land == "CN" else 1.57)
            ax.set_axis_off()
            ax.set_title(NAMES[i])
        fig.colorbar(
            plt.cm.ScalarMappable(norm=norm, cmap=cmap),
            ax=axes,
            orientation="horizontal",
            shrink=0.5,
            label="E4   P50  (USD/t CO)",
        )
        fig.suptitle(f"{title} {YEAR}   /   主排名成本分布，灰色地区未入主排名", fontsize=15)
        finish(fig, land + "_map")
    primary = [r for r in regions if r["status"] == "primary"]
    fig, ax = plt.subplots(figsize=(10, 5), layout="constrained")
    for i, route in enumerate(NAMES):
        for land, marker in zip(LANDS, ["o", "^"]):
            ls = [q(r, i) for r in primary if r["id"].startswith(land)]
            ax.scatter(
                [v["p50"] for v in ls],
                [100 * v["cv"] for v in ls],
                s=53,
                alpha=0.84,
                marker=marker,
                color=COLORS[i],
                label=route + " / " + LANDS[land],
            )
    ax.grid(alpha=0.15)
    ax.legend(ncol=2)
    ax.set(title="主排名   /   成本与风险", xlabel="E4   P50  (USD/t CO)", ylabel="变异系数 (%)")
    finish(fig, "risk")
    fig, axes = plt.subplots(1, len(groups), figsize=(6 * len(groups), 10), layout="constrained")
    for ax, status in zip(axes, groups):
        ls = sorted((r for r in regions if r["status"] == status), key=win, reverse=True)
        a = np.array([[r["pairs"]["E" + str(j)]["probability"] for j in range(5)] for r in ls])
        ax.imshow(
            a,
            cmap=LinearSegmentedColormap.from_list("win", [COLORS[1], "#ffffff", COLORS[0]]),
            vmin=0,
            vmax=1,
            aspect="auto",
        )
        for (i, j), v in np.ndenumerate(a):
            ax.text(
                j,
                i,
                f"{v:.1%}",
                ha="center",
                va="center",
                color="white" if abs(v - 0.5) > 0.27 else "#192c47",
                fontsize=8,
            )
        ax.set(
            yticks=range(len(ls)),
            yticklabels=[r["name"] for r in ls],
            xticks=range(5),
            xticklabels=["E0", "E1", "E2", "E3", "E4"],
            title=CLASSES[status],
        )
        ax.tick_params(labelsize=8)
    fig.suptitle("GAP 成本更低的配对比例   /   蓝色倾向低温电解，绿色倾向 GAP", fontsize=15)
    finish(fig, "probability")
    primary.sort(key=win)
    fig, ax = plt.subplots(figsize=(10, 8), layout="constrained")
    for i, r in enumerate(primary):
        p = r["pairs"]["E4"]
        color = COLORS[0 if win(r) > 0.5 else 1]
        ax.plot([p["p05"], p["p95"]], [i, i], lw=2, c=color)
        ax.plot(p["p50"], i, "o", color=color)
    ax.axvline(0, color="#b4542f", ls="--")
    ax.set(
        yticks=range(len(primary)),
        yticklabels=[r["name"] for r in primary],
        xlabel="电解减 GAP  (USD/t CO)",
        title="主排名   /   配对成本差中位数及 P5–P95 区间",
    )
    finish(fig, "difference")
    for kind, title in [
        ("cost", "E0 成本构成"),
        ("coverage", "E0 已建模成本覆盖率"),
        ("shares", "E4 不确定性来源"),
        ("drivers", "E4 经济参数方差贡献"),
    ]:
        fig, axes = plt.subplots(1, 2, figsize=(14, 9), layout="constrained")
        for i, ax in enumerate(axes):
            left = np.zeros(len(primary))
            keys = list(dict.fromkeys(k for r in primary for k in r["rows"][i][kind]))
            for j, k in enumerate(keys):
                v = np.array([r["rows"][i][kind].get(k, 0) for r in primary]) * (
                    1 if kind == "cost" else 100
                )
                ax.barh(range(len(primary)), v, left=left, color=COLORS[j], label=LOOKUP[k], height=0.65)
                left += v
            ax.set(
                yticks=range(len(primary)),
                yticklabels=[r["name"] for r in primary],
                xlabel="USD/t CO" if kind == "cost" else "%",
            )
            ax.set_title(NAMES[i], pad=36)
            ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1), ncol=3, fontsize=8, frameon=False)
        fig.suptitle("主排名   /   " + title, fontsize=15)
        finish(fig, kind)


def write(data):
    regions = data["regions"]
    complete = [r for r in regions if r["rows"]]
    primary = [r for r in complete if r["status"] == "primary"]
    proxy = [r for r in complete if r["status"] == "proxy"]
    missing = [r for r in regions if not r["rows"]]
    exploratory = [r for r in complete if r["status"] == "exploratory"]
    valid = read(TARGET / "validation.json")
    lines = [
        "# D01 区域制 CO 成本与技术比较",
        "",
        f"{YEAR} 年共筛查 {len(regions)} 个地区。{len(primary)} 个进入主排名，{len(proxy)} 个归入代理估算，{len(exploratory)} 个仅供探索，{len(missing)} 个无适用电价。每组 {data['samples']:,} 次配对，种子 {data['seed']}。成本单位为 USD/t CO。",
        "",
        f"论文复现基准为 GAP {data['baseline'][0]:,.2f}、低温电解 {data['baseline'][1]:,.2f}。当前仅完成部分地区化。原文的未来风电假设已替换为年度工业电价。",
        "",
        "[交互式网页](dashboard.html)　[方法与数据来源](methodology.md)　[完整成本表](excel/lcop_comparison.xlsx)　[参数映射](excel/parameter_mapping.xlsx)",
        "",
    ]
    for name, lst in [("主排名", primary), ("代理估算", proxy), ("探索性情景", exploratory)]:
        if not lst:
            continue
        lines += ["## " + name, ""]
        if lst is exploratory:
            lines += ["本组依赖跨地区电价、远档位外推或缺失原料代理。模型建议待复核，不能据此作选址判断。", ""]
        lower = [r for r in lst if win(r) > 0.5]
        reverse = [r for r in lst if 1 - win(r) - r["pairs"]["E4"]["ties"] / data["samples"] > 0.5]
        crossing = sum(r["pairs"]["E4"]["p05"] <= 0 <= r["pairs"]["E4"]["p95"] for r in lst)
        lines += [
            f"{len(lower)} 个地区的 GAP 较低概率超过一半，{len(reverse)} 个地区的低温电解较低概率超过一半。{crossing} 个地区的配对成本差 P5–P95 包含零。"
        ]
        if reverse:
            lines += ["", "低温电解较低概率超过一半的地区包括" + "、".join(r["name"] for r in reverse) + "。"]
        for i, tech in enumerate(NAMES):
            best = min(lst, key=lambda r: q(r, i)["p50"])
            y = q(best, i)
            mean = np.mean([r["rows"][i]["coverage"]["local"] for r in lst])
            drivers = [max(r["rows"][i]["drivers"], key=r["rows"][i]["drivers"].get) for r in lst]
            driver = max(sorted(set(drivers)), key=drivers.count)
            lines += [
                "",
                f"- {tech}的组内最低 P50 在{best['name']}，为 {y['p50']:,.2f}（P5–P95 为 {y['p05']:,.2f} 至 {y['p95']:,.2f}）。当地直接成本覆盖率的地区均值为 {mean:.1%}。{drivers.count(driver)} 个地区以{LABELS[driver]}的方差贡献最大。",
            ]
        lines += [
            "",
            "组内按 GAP 中位数升序。成本差按同次抽样的电解减 GAP 计算，正值表示 GAP 更低。",
            "",
            "|地区|GAP P50|电解 P50|差值 P5|差值 P50|差值 P95|GAP 较低概率|",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
        for r in sorted(lst, key=lambda r: q(r, 0)["p50"]):
            p = r["pairs"]["E4"]
            lines.append(
                f"|{r['name']}|{q(r,0)['p50']:,.2f}|{q(r,1)['p50']:,.2f}|{p['p05']:,.2f}|{p['p50']:,.2f}|{p['p95']:,.2f}|{win(r):.2%}|"
            )
        lines.append("")
    lines += [
        "## 结果图集",
        "",
        "E0 为固定值，E1 仅库价，E2 仅论文，E3 仅迁移与代理，E4 综合。地图与风险、成本及贡献图展示主排名。各组完整数据可在网页切换。",
        "",
    ]
    for key, title in [
        ("CN_map", "中国区域分布"),
        ("EU_map", "欧洲区域分布"),
        ("CN_ranking", "中国成本区间"),
        ("EU_ranking", "欧洲成本区间"),
        ("probability", "配对概率"),
        ("difference", "成本差"),
        ("cost", "年化成本构成"),
        ("risk", "风险与成本"),
        ("coverage", "数据覆盖"),
        ("shares", "不确定性来源"),
        ("drivers", "参数贡献"),
    ]:
        lines += [f"![{title}](figures/{key}.png)", f"[下载{title}矢量图](figures/{key}.svg)", ""]
    lines += [
        "## 限制与复核",
        "",
        "本年所有地区均可计算，代理假设和留一误差见方法说明。"
        if not missing
        else "缺少可比大工业电价的地区包括" + "、".join(r["name"] for r in missing) + "。这些地区没有填入零值或论文风电价。",
        "",
        "欧洲 CO₂ 库价均为同一外部模型值，无法据此校准地区差异，保留系谱不确定性。" if ANNUAL else "",
        "",
        "主排名仍含规格代理。活性炭等级及 CO₂ 供货边界需核实。建厂系数取 1，人工及水价用美国 CPI 近似。价格分布及迁移误差含工程先验，区间未计技术性能、缺口和政策变化。不得由此推断实际项目盈利概率。",
        "",
    ]
    for gap in data["gaps"]:
        lines.append(f"- {'GAP' if 'GAP' in gap['route'] else '低温电解'} / {gap['category']}　{gap['basis']}")
    lines += [
        "",
        f"逐样本复核 {valid['lcop_samples']:,} 个 LCOP 值（含 E0 重复对照），最大绝对误差 {valid['max_error']:.2e} USD/t CO。完整来源见[覆盖表](excel/economic_coverage.xlsx)与[不确定性表](excel/uncertainty_analysis.xlsx)。",
    ]
    (TARGET / "report.md").write_text("\n".join(lines) + "\n")
    base = (HERE.parent / "scenario_uq/methodology.md").read_text()
    extra = (HERE / "methodology.md").read_text()
    if ANNUAL:
        from annual_method import describe

        (TARGET / "methodology.md").write_text(describe(data, base, extra))
    else:
        (TARGET / "methodology.md").write_text(
            extra + "\n\n## 附录　原江苏与德国验证案例的计算约定\n\n" + base.replace("# D01 经济情景与不确定性计算方法", "")
        )
    charts(complete)


if __name__ == "__main__":
    write(read(TARGET / "data/dashboard_data.json"))
