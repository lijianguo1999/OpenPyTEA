"""Render the selected BREX price scenarios from saved OpenPyTEA results."""
import json
from pathlib import Path
import numpy as np
import matplotlib as mpl
mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.patches import Patch

ROOT = Path(__file__).resolve().parent / "cn_eu"
OUT = ROOT / "figures"
ROUTES = {"pre": ("预处理", "main", "#275da6"), "hydro": ("湿法", "expanded", "#087e70"),
          "pyro": ("火法", "expanded", "#bb602a")}
INPUTS = {"power": ("电力", "#275da6"), "acid": ("硫酸", "#d3782b"),
          "caustic": ("烧碱", "#8262a5"), "lime": ("熟石灰", "#56a089"),
          "gas": ("天然气", "#bc5260")}
mpl.rcParams.update({"font.family": "sans-serif", "font.sans-serif": [
    "Noto Sans CJK SC", "Noto Sans CJK JP", "Microsoft YaHei", "DejaVu Sans"],
    "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
    "hatch.linewidth": .6, "font.size": 10})

def main():
    data = json.loads((ROOT / "all_results.json").read_text(encoding="utf-8"))
    rows = {}
    for r in data:
        if r["selected"] and r["mode"] == ROUTES[r["route"]][1]:
            k = (r["year"], r["library"], r["region"], r["route"])
            assert k not in rows
            rows[k] = r
    names = {lib: sorted({r["region"] for r in rows.values() if r["library"] == lib})
             for lib in ("CN", "EU")}
    assert len(rows) == 984 and [len(n) for n in names.values()] == [31, 51]
    plotted = [r for r in rows.values() if r["usd_per_t"] is not None]
    for r in plotted:
        assert abs(r["usd_per_t"]-r["baseline"]-sum(r["contributions"].values())) < 1e-7
    percent = lambda r: 100*(r["usd_per_t"] / r["baseline"]-1)
    def limits(values):
        a,b=min(0,min(values)),max(0,max(values))
        return a-(b-a)*.045,b+(b-a)*.07
    shared = limits([percent(r) for r in plotted])
    OUT.mkdir(exist_ok=True)
    with PdfPages(OUT / "BREX_柱状图合集.pdf") as pdf:
        for year in (2024,2023,2022,2021):
            fig,axes=canvas(year,names,rows,"三条路线的处理成本变化")
            for ax,(lib,regions) in zip(axes,names.items()):
                for y,region in enumerate(regions):
                    for j,(route,(_,_,color)) in enumerate(ROUTES.items()):
                        r=rows[year,lib,region,route]
                        if r["usd_per_t"] is None:
                            continue
                        ax.barh(y+(j-1)*.245,percent(r),height=.215,color=color,
                                edgecolor="white",linewidth=.35,hatch="///" if r["fallback"] else None,zorder=3)
                ax.set_xlim(shared)
                ax.set_xlabel("相对该路线论文中国基准的成本变化（%）")
            handles=[Patch(color=c,label=t) for t,_,c in ROUTES.values()]
            handles.append(Patch(facecolor="#526378",edgecolor="white",hatch="///",label="部分投入沿用参考价"))
            finish(fig,pdf,f"routes_{year}",handles,"预处理与火法按电池包计，湿法按黑粉计。百分比用于比较对价格的敏感程度。灰色 × 表示缺指定档电价。")
        for route,(label,_,_) in ROUTES.items():
            fig,axes=canvas(2024,names,rows,f"{label}的地区价格贡献", route)
            rr=[r for r in plotted if r["year"]==2024 and r["route"]==route]
            keys=[k for k in INPUTS if any(k in r["contributions"] for r in rr)]
            shared_delta=limits([sum(v for v in r["contributions"].values() if v*sign>0)
                                 for r in rr for sign in (-1,1)])
            for ax,(lib,regions) in zip(axes,names.items()):
                for y,region in enumerate(regions):
                    r=rows[2024,lib,region,route]
                    if r["usd_per_t"] is None:
                        continue
                    pos=neg=0
                    for k in keys:
                        v=r["contributions"].get(k,0)
                        ax.barh(y,v,left=pos if v>=0 else neg,height=.62,color=INPUTS[k][1],zorder=3)
                        pos+=max(v,0)
                        neg+=min(v,0)
                    ax.plot(r["delta"],y,"o",markerfacecolor="white" if r["fallback"] else "#182e45",
                            markeredgecolor="#182e45",ms=4,zorder=4)
                ax.set_xlim(shared_delta)
                ax.set_xlabel("相对论文中国基准的成本变化（美元/吨"+("黑粉" if route=="hydro" else "电池包")+"）")
            handles=[Patch(color=INPUTS[k][1],label=INPUTS[k][0]) for k in keys]
            finish(fig,pdf,f"contributions_{route}_2024",handles,"圆点为各项贡献之和，空心圆点表示部分投入沿用参考价。灰色 × 表示缺指定档电价。")

def canvas(year,names,rows,title,route="pre"):
    fig,axes=plt.subplots(1,2,figsize=(15,13.5),gridspec_kw={"width_ratios":[1,1.45]})
    fig.subplots_adjust(left=.15,right=.97,top=.85,bottom=.09,wspace=.31)
    fig.text(.075,.954,f"{year} 年  |  {title}",fontsize=23,weight="bold",color="#15324b")
    fig.text(.075,.917,"BREX  ·  NMC811  ·  年处理 1 万吨  ·  中国含 110 kV 两部制与欧洲 ID 档",fontsize=12,color="#465e74")
    for ax,(lib,regions) in zip(axes,names.items()):
        ticks=[]
        for y,region in enumerate(regions):
            missing=rows[year,lib,region,route]["usd_per_t"] is None
            ticks.append(("× " if missing else "")+region)
            if y%2==0:
                ax.axhspan(y-.5,y+.5,color="#f1f5f8",lw=0)
        ax.set_yticks(range(len(regions)),ticks)
        ax.set_ylim(len(regions)-.5,-.5)
        ax.tick_params(axis="y",length=0,labelsize=9)
        for tick,region in zip(ax.get_yticklabels(), regions):
            if rows[year,lib,region,route]["usd_per_t"] is None:
                tick.set_color("#677384")
        n=sum(rows[year,lib,r,route]["usd_per_t"] is not None for r in regions)
        ax.set_title(f"{lib}_SCENARIO  ·  {n}/{len(regions)} 个地区有指定档电价",loc="left",pad=10)
        ax.axvline(0,color="#273f55",lw=.85,zorder=2)
        ax.grid(axis="x",alpha=.2)
        ax.set_axisbelow(True)
    return fig,axes

def finish(fig,pdf,stem,handles,note):
    fig.legend(handles=handles,loc="upper left",bbox_to_anchor=(.071,.90),ncol=len(handles),frameon=False)
    fig.text(.075,.038,note,color="#465e74")
    fig.text(.075,.019,"工艺单耗含假设。地区和年份差异来自情景价格输入。",color="#465e74")
    pdf.savefig(fig)
    for ext in ("png","svg"):
        fig.savefig(OUT / f"{stem}.{ext}",dpi=155)
    plt.close(fig)

if __name__ == "__main__":
    main()
