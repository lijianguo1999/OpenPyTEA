"""Create annual SVG charts of absolute costs from the saved BREX results."""
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

import matplotlib as mpl
mpl.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent / "cn_eu"
FIGS = ROOT / "figures"
TECH = [
    ("pre", "预处理", "电池包", "#285eac", 750),
    ("hydro", "湿法", "黑粉", "#007b6a", 3000),
    ("pyro", "直接火法", "电池包", "#b95724", 3000),
]
AREA = {"陕西省榆林市":"陕西·榆林", "广东省惠州市":"广东·惠州", "内蒙古自治区西部地区":"内蒙古西部"}
mpl.rcParams.update({"font.family":"sans-serif","font.sans-serif":["Noto Sans CJK SC","Noto Sans CJK JP","Microsoft YaHei"],
                     "svg.fonttype":"path","svg.hashsalt":"brex_lcop","hatch.linewidth":.6})


def chart(rows, lib, year, path):
    names = sorted({r["region"] for r in rows})
    lookup = {(r["region"],r["route"]): r for r in rows}
    assert len(lookup)==len(rows)==3*len(names)
    n=len(names)
    labels=[AREA.get(lookup[k,"pre"]["area"], k) for k in names]
    valid=sum(lookup[k,"pre"]["usd_per_t"] is not None for k in names)
    height=2.75+.325*n
    fig,axs=plt.subplots(1,3,figsize=(16,height))
    fig.subplots_adjust(left=.115,right=.984,wspace=.075,top=1-1.82/height,bottom=.93/height)
    def title(y,t,size,color="#16324a",weight="normal"):
        fig.text(.031,1-y/height,t,fontsize=size,color=color,weight=weight,va="center")
    region,band=("中国","两部制含 110 kV 档") if lib=="CN" else ("欧洲","非居民 ID 档")
    title(.35,f"{year} 年  ·  {region}各地区的平准化处理成本（LCOP）",22,weight="bold")
    title(.78,f"BREX    /    NMC811    /    年处理 1 万吨    /    {band}    /    {valid} 个地区有指定档电价，{n-valid} 个采用参考电价",12,"#466079")
    for j,(ax,(key,tech,feed,color,limit)) in enumerate(zip(axs,TECH)):
        ax.set_title(f"{tech}   ·   美元/吨{feed}",fontsize=14,color=color,loc="left",pad=12,weight="bold")
        ax.set_xlim(0,limit*1.31)
        ax.set_xticks([0,limit//3,limit*2//3,limit])
        ax.xaxis.tick_top()
        ax.set_ylim(n-.5,-.5)
        ax.set_yticks(range(n), labels if not j else [""]*n)
        ax.tick_params(length=0,pad=7,labelsize=11,colors="#29445b")
        ax.tick_params(axis="x",labelsize=10,colors="#526779")
        ax.spines[:].set_visible(False)
        for x in ax.get_xticks():
            ax.axvline(x,lw=.75,color="#dbe3eb",zorder=1)
        for i,k in enumerate(names):
            r=lookup[k,key]
            v=r["reference_filled_usd_per_t"]
            missing=r["usd_per_t"] is None
            assert missing==("power" in r["fallback"]) and 0<v<=limit
            assert missing or r["usd_per_t"]==v
            if i%2==0:
                ax.axhspan(i-.5,i+.5,color="#f4f7fa",lw=0,zorder=0)
            ax.barh(i,v,height=.59,color="#dae1e8" if missing else color,
                    edgecolor="#8997a4" if missing else "none",hatch="////" if missing else "",linewidth=0,zorder=2)
            suffix="*" if set(r["fallback"])-{"power"} else ""
            ax.text(limit*1.285,i,f"{v:,.2f}{suffix}",ha="right",va="center",
                    color="#566879" if missing else "#132e44",fontsize=11)
    title(height-.59,"彩色柱使用指定档电价。灰色斜纹柱缺该档电价，按 0.60 元/千瓦时估算。星号 * 表示另有药剂或燃料沿用参考价。",11)
    title(height-.28,"三列均从零起画，预处理刻度不同。请在同一列内比较地区。湿法以黑粉为进料，单耗为情景假设。",10,"#50677d")
    fig.savefig(path,metadata={"Date":None})
    if year==2024 and lib=="CN":
        fig.savefig("/tmp/brex_absolute_check.png",dpi=75)
    plt.close(fig)


def main():
    results=json.loads((ROOT/"all_results.json").read_text(encoding="utf-8"))
    selected=[r for r in results if r["selected"] and r["mode"]==("main" if r["route"]=="pre" else "expanded")]
    assert len(selected)==984
    doc=ROOT/"BREX_2021-2024_各地区LCOP.md"
    text=["# BREX 各地区的平准化处理成本（LCOP）","",
          "2021–2024 年，每行对应一个地区。柱长表示每吨进料的处理成本，右侧数字单位为美元/吨，保留两位小数。每列在四年和中欧两组图中使用相同刻度。","",
          "**彩色柱**使用指定档位电价。**灰色斜纹柱**表示缺该档电价，暂按 0.60 元/千瓦时估算，不能据此判断当地电价优势。星号 * 表示还有药剂或燃料使用模型参考价。","",
          "预处理使用电价情景，湿法与直接火法使用扩展情景。固定 NMC811、年处理量 1 万吨、工资和投资。预处理和火法按废电池包计，湿法按黑粉计。单耗含假设，处理成本不含进料采购和回收物销售收入。","",
          "中国选含 110 kV 的两部制档，采用 7.20 元/美元。欧洲选年用电 2,000 至不足 20,000 MWh 的 ID 档，采用表内年度汇率。年份指价格情景年份，部分价格由指数回推或全国报价补齐。",""]
    paths=[]
    for year in range(2024,2020,-1):
        text.extend([f"## {year} 年",""])
        for lib,name in [("CN","中国"),("EU","欧洲")]:
            path=FIGS/f"lcop_{lib}_{year}.svg"
            rows=[r for r in selected if r["library"]==lib and r["year"]==year]
            chart(rows,lib,year,path)
            link=path.relative_to(ROOT)
            text.extend([f"### {name} · {year} 年","",f"![{name} {year} 年各地区 LCOP]({link})","",f"[放大查看 SVG]({link})",""])
            paths.append(path)
    doc.write_text("\n".join(text),encoding="utf-8")
    with ZipFile(doc.with_suffix(".zip"),"w",ZIP_DEFLATED) as bundle:
        for path in [doc,*paths]:
            bundle.write(path,path.relative_to(ROOT))

if __name__=="__main__":
    main()
