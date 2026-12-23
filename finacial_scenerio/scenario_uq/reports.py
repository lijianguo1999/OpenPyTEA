from pathlib import Path
import shutil
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties
import numpy as np
from paper_uq import OUT, read

NAMES = {"GAP": "GAP", "Electrolysis": "低温电解"}
COLORS = ["#116966", "#36578D", "#BA5B22"]


def write(data):
    settings = data["settings"]
    n = settings["samples"]
    scenarios = data["scenarios"]

    def name(s):
        return settings["regions"][s["region"]]["name"]

    def folder(s):
        return OUT / f"{s['region']}_{settings['year']}"

    shutil.copyfile(
        Path(__file__).with_name("methodology.md"),
        OUT / "methodology.md",
    )
    lines = [
        "# D01 两地制 CO 成本比较",
        "",
        f"2024 年部分地区化，单位 USD/t CO。每组 {n:,} 次，种子 {settings['seed']}。原论文确定性基准为 GAP {data['original'][0]:.2f}，低温电解 {data['original'][1]:.2f}。",
        "",
        "## 综合不确定性 E4",
        "",
        "|地区|路线|确定值 E0|均值|P5|P50|P95|",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for s in scenarios:
        for base, x in zip(
            s["results"][:2], s["results"][-2:]
        ):
            lines.append(
                f"|{name(s)}|{NAMES[x['route']]}|{base['mean']:,.2f}|{x['mean']:,.2f}|{x['p05']:,.2f}|{x['p50']:,.2f}|{x['p95']:,.2f}|"
            )
    lines += [
        "",
        "![两路线分布](lcop_distribution.png)",
        "",
        "## 同一市场条件下的成本差",
        "",
        "|地区|GAP 较低次数|GAP 较低概率|电解减 GAP 的 P5|P50|P95|",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for s in scenarios:
        d = s["paired"][-1]
        lines.append(
            f"|{name(s)}|{d['gap_wins']:,}|{d['probability']:.2%}|{d['p05']:.2f}|{d['p50']:.2f}|{d['p95']:.2f}|"
        )
    lines += [
        "",
        "两地均以 GAP 较低的样本居多。分位区间基于所选工程先验。两条路线使用同一组电价和 CO₂ 抽样，差值的中位数由配对样本直接计算。",
        "",
        "## 哪些假设最值得复核",
        "",
        "![方差来源](uncertainty_contribution.png)",
        "",
    ]
    for s in scenarios:
        carbon = next(
            r
            for r in read(folder(s) / "mapping.json")
            if r["key"] == "activated_charcoal_norit_kg"
        )
        threshold = (
            carbon["value"] + s["paired"][0]["mean"] / 216
        )
        lines.append(
            f"- {name(s)}的活性炭代理价为 {carbon['value']:.3f} USD/kg。按 GAP 每吨 CO 需要 216 kg 炭、其他参数固定于 E0 计算，炭价升至 {threshold:.3f} USD/kg 时两条路线成本相同。"
        )
    lines += [
        "",
        "德国 CO₂ 外部模型价约 0.00486 USD/kg，供货边界未知。江苏液态 CO₂ 及两地通用活性炭需要向供应商核实。资本地区系数取 1，工资及水价按美国 CPI 更新。两地均保留相同资本及固定费中心值。优先复核德国活性炭交付价、当地工资和建厂系数。",
        "",
        "## 分组实验",
        "",
        "E0 为确定值，E1 仅库价，E2 仅沿用的论文参数，E3 仅迁移和代理，E4 为综合情景。下表为各组标准差，份额为解析 Shapley 方差归因。",
        "",
        "|地区|技术|E0|E1|E2|E3|E4|库价份额|论文份额|迁移代理份额|",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for s in scenarios:
        for route, q in s["variance"].items():
            lines.append(
                f"|{name(s)}|{NAMES[route]}|"
                + "|".join(
                    f"{r['std']:.2f}"
                    for r in s["results"]
                    if r["route"] == route
                )
                + "|"
                + "|".join(
                    f"{v:.1%}" for v in q["shares"].values()
                )
                + "|"
            )
    lines += [
        "",
        "## 费用覆盖仍需复核",
        "",
        f"原有 {len(data['coverage_gaps'])} 项费用未披露，下列费用未进入分布，区间不覆盖其潜在影响。",
        "",
    ]
    for g in data["coverage_gaps"]:
        lines.append(
            f"- {'GAP' if 'GAP' in g['route'] else '低温电解'} / {g['category']}。{g['basis']}"
        )
    lines += [
        "",
        "[换算及计算方法](methodology.md)　[结果与输入指纹](comparison.json)",
        "",
        f"与独立年化公式逐样本比较，最大绝对误差为 {max(s['max_abs_error'] for s in scenarios):.2e} USD/t CO。",
    ]
    (OUT / "report.md").write_text("\n".join(lines) + "\n")
    fp = Path(
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
    )
    if fp.exists():
        plt.rcParams["font.family"] = FontProperties(
            fname=fp
        ).get_name()
    plt.rcParams.update(
        {
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.spines.left": False,
            "axes.edgecolor": "#BBBBBB",
            "text.color": "#233B50",
            "font.size": 11,
        }
    )
    fig, axes = plt.subplots(
        1,
        2,
        figsize=(12, 4.3),
        sharex=True,
        sharey=True,
        layout="constrained",
    )
    fig.suptitle(
        "2024 年制 CO 成本分布   /   综合情景 E4", fontsize=16
    )
    for s, ax in zip(scenarios, axes):
        with np.load(folder(s) / "samples.npz") as samples:
            for route, color in zip(NAMES, COLORS):
                y = samples["E4__" + route]
                median = np.median(y)
                ax.hist(
                    y,
                    bins=np.arange(0, 6001, 35),
                    weights=np.full(len(y), 100 / len(y)),
                    histtype="stepfilled",
                    alpha=0.72,
                    color=color,
                    label=f"{NAMES[route]}   P50 = {median:,.0f}",
                )
                ax.axvline(
                    median, color=color, ls="--", lw=1.5
                )
        ax.set(
            title=name(s),
            xlabel="LCOP   (USD/t CO)",
            xlim=(650, 3050),
        )
        ax.legend(frameon=False, fontsize=10)
        ax.grid(axis="y", alpha=0.18)
    axes[0].set_ylabel("每 35 USD/t 区间的样本占比 (%)")
    fig.savefig(OUT / "lcop_distribution.png", dpi=180)
    plt.close(fig)
    fig, ax = plt.subplots(
        figsize=(10, 3.6), layout="constrained"
    )
    rows = [
        (name(s) + "   " + NAMES[r], v["shares"])
        for s in scenarios
        for r, v in s["variance"].items()
    ]
    pos = np.arange(len(rows))
    left = np.zeros(len(rows))
    for key, label, c in zip(
        ["db", "paper", "transfer"],
        ["数据库价格", "论文经济参数", "迁移和代理"],
        COLORS,
    ):
        sizes = np.array([v[key] for _, v in rows])
        bars = ax.barh(
            pos,
            sizes,
            left=left,
            color=c,
            label=label,
            height=0.62,
        )
        ax.bar_label(
            bars,
            labels=[f"{x:.1%}" for x in sizes],
            label_type="center",
            color="white",
            fontsize=9,
        )
        left += sizes
    ax.set(
        yticks=pos,
        yticklabels=[k for k, _ in rows],
        xticks=[],
        xlim=(0, 1),
    )
    ax.set_title(
        "LCOP 方差份额   /   Shapley 分解", fontsize=15, pad=12
    )
    ax.invert_yaxis()
    ax.legend(
        loc="upper center",
        bbox_to_anchor=(0.5, 0),
        frameon=False,
        ncol=3,
    )
    ax.spines["bottom"].set_visible(False)
    fig.savefig(
        OUT / "uncertainty_contribution.png", dpi=180
    )
    plt.close(fig)
