"""Build the BREX processing-cost scenarios, run OpenPyTEA and check per-tonne costs."""
import json
import hashlib
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = HERE / "results"
FX = 7.2
TONNES = 10000
DAILY = TONNES / 300
CRF = .1 / (1 - 1.1**-10)
REGIONS = {"xinjiang": ("新疆",3381), "jiangsu": ("江苏",3637), "henan": ("河南",7441),
           "tianjin": ("天津",1665), "shandong": ("山东",2417)}
ITEMS = {"工业/商业电价":"power", "硫酸":"acid", "NaOH":"caustic", "氢氧化钙":"lime", "天然气":"gas"}
# CNY per kWh or kg. Common reference prices are assumptions, not BREX quotes.
BASE = dict(power=.60, acid=1.7585, caustic=2.30, lime=.732, gas=6.5578)
# feed, paper processing cost, estimated ACC fraction, assumed consumption per t
ROUTES = {
    "pre": ("battery",554.2,.47,dict(power=500)),
    "hydro": ("black_mass",1151.1,.24,dict(power=250,acid=900,caustic=300,lime=100)),
    "pyro": ("battery",1945.4,.43,dict(power=1200,acid=350,caustic=150,lime=80,gas=25)),
}

def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf8')

def snapshot(path):
    from openpyxl import load_workbook
    book = load_workbook(path,read_only=True,data_only=True)
    prices = {code:{} for code in REGIONS}
    for i,row in enumerate(book["价格汇总"].values,1):
        if row[6]!=2024 or row[1] not in ITEMS:
            continue
        for code,(province,power_row) in REGIONS.items():
            key = ITEMS[row[1]]
            if row[4]!=province or (key=="power" and i!=power_row):
                continue
            assert key not in prices[code]
            assert row[8]==("CNY/kWh" if key=="power" else "CNY/kg"),row[:10]
            prices[code][key]=dict(cell=f"H{i}",item=row[1],match=row[2],province=province,
                price=row[7],unit=row[8],quality=row[16],anchor=row[17],voltage=row[14],days=row[26])
    book.close()
    assert all(set(v)==set(BASE) for v in prices.values())
    save(HERE/"source_snapshot.json",dict(file=path.name,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
         sheet="价格汇总",year=2024,field="平均价",prices=prices))

def make_plant(name,route,prices):
    feed,total,share,usage = ROUTES[route]
    fci = total*share*TONNES/CRF
    residual = total*(1-share)-sum(q*BASE[k]/FX for k,q in usage.items())
    assert residual>0
    equip = dict(name="Aggregate FCI proxy",param=0,process_type="Solids",category="Other",
                 type="Installed plant",material="Carbon steel",purchased_cost=fci,cost_year=2024,
                 target_year=2024,material_factor=1,erection_factor=0,instrumentation_factor=0,
                 piping_factor=0,electrical_factor=0,civil_factor=0,structural_factor=0,lagging_factor=0)
    fixed = dict.fromkeys(("supervision_costs direct_salary_overhead laboratory_charges maintenance_costs "
        "taxes_insurance_costs rent_of_land_costs environmental_charges operating_supplies "
        "interest_working_capital patents_royalties distribution_selling_costs RnD_costs").split(),0)
    fixed["general_plant_overhead"]=residual*TONNES
    plant=dict(plant_name=name,process_type="Solids",country="China",region="indigenous",loc_factor=1,
        currency="USD",interest_rate=.1,project_lifetime=11,plant_utilization=300/365,tax_rate=0,
        capex_ramp=[1],production_ramp=[0,1],operators_hired=0,working_capital=0,
        fixed_capital_components=dict(osbl=0,dne=0,contingency=0),fixed_opex_components=fixed,
        plant_products={feed+"_processed_t":dict(production=DAILY,price=0)},
        variable_opex_inputs={k:dict(consumption=q*DAILY,price=prices[k]/FX) for k,q in usage.items()})
    return dict(name=name,equipment=[equip],plant=plant)

def main():
    if len(sys.argv)>1:
        snapshot(Path(sys.argv[1]))
    local=json.loads((HERE/"source_snapshot.json").read_text())["prices"]
    plants=[]
    rows=[]
    for region in ["base",*REGIONS]:
        for route,(_,total,share,usage) in ROUTES.items():
            modes=["base"] if region=="base" else ["main","expanded"]
            for mode in modes:
                name=f"{route}_{region}_{mode}"
                keys=set()
                if mode=="main":
                    keys={"power","acid"} if route=="hydro" else {"power"}
                elif mode=="expanded":
                    if route=="pre":
                        continue
                    keys=set(usage)
                prices={k:local[region][k]["price"] if k in keys else BASE[k] for k in usage}
                plants.append(make_plant(name,route,prices))
                changes={k:q*(prices[k]-BASE[k])/FX for k,q in usage.items()}
                rows.append(dict(name=name,region=region,route=route,mode=mode,feed=ROUTES[route][0],
                    paper_usd_t=total,delta_usd_t=changes,replaced=sorted(keys)))
    project=dict(project=dict(name="BREX NMC811 China",description="Calibrated processing USD/t feed. Assumed intensities. See README.zh-CN.md."),active_plant=0,plants=plants,
        analysis={k:dict(run=k in ("levelized_cost","variable_opex")) for k in
            ("levelized_cost","variable_opex","sensitivity","tornado","monte_carlo")},
        output=dict(directory=str(OUT.relative_to(ROOT)/'run'),save_json=True,save_plots=False))
    save(HERE/"project.json",project)
    OUT.mkdir(exist_ok=True)
    with (OUT/"run.log").open("w") as log:
        subprocess.run([sys.executable,"-m","openpytea.cli","run",str(HERE/"project.json"),"-o",str(OUT/"run")],
            env=dict(os.environ,PYTHONPATH=str(ROOT/"src"),MPLBACKEND="Agg"),cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,check=True)
    for row in rows:
        name=row["name"]
        data=json.loads(next((OUT/"run").rglob(name+"_plant_results.json")).read_text())
        value=data["metrics"]["levelized_cost"]
        expected=row["paper_usd_t"]+sum(row["delta_usd_t"].values())
        assert abs(value-expected)<1e-6,(name,value,expected)
        row["lcop_usd_t"]=value
        row["error_usd_t"]=value-expected
        fci=data["capital_costs"]["fixed_capital"]
        row.update(fci_usd=fci,brex_working_capital_usd=.15*fci,brex_tci_usd=1.15*fci)
    save(OUT/"comparison.json",rows)
    report(rows)

def plot_costs(values):
    from matplotlib.figure import Figure
    from matplotlib import rc_context

    ink, muted, blue, teal = "#142f44", "#50677a", "#4266b0", "#007d72"
    with rc_context({"font.family":"sans-serif", "font.sans-serif":[
            "Noto Sans CJK SC","Noto Sans CJK JP","Microsoft YaHei","PingFang SC","DejaVu Sans"]}):
        fig = Figure(figsize=(15, 6.6), facecolor="white")
        fig.text(.04,.9,"BREX  |  五地电池回收处理成本",fontsize=23,weight="bold",color=ink)
        fig.text(.04,.832,"NMC811    /    年处理 1 万吨    /    美元每吨进料    /    虚线为论文中国基准",fontsize=13,color=muted)
        for i,(route,title) in enumerate([("pre","预处理 · 电池包"),("hydro","湿法 · 黑粉"),("pyro","火法 · 电池包")]):
            ax = fig.add_axes([[.069,.35,.69][i],.255,.176,.405])
            baseline = values["base",route,"base"]
            ax.set_title(f"{title}     基准 {baseline:,.2f}",loc="left",fontsize=14,pad=28,color=ink,weight="bold")
            ax.axvline(baseline,ls="--",color="#7e8d9a",lw=1.3)
            modes = [("main","主情景",blue,1.28,0 if i==0 else -.12)]
            if i:
                modes.append(("expanded","扩展情景",teal,1.59,.12))
            for mode,label,color,col,dy in modes:
                ax.text(col,1.02,label,transform=ax.transAxes,ha="right",color=color,fontsize=11)
                for j,code in enumerate(REGIONS):
                    v=values[code,route,mode]
                    ax.hlines(j+dy,baseline,v,color=color,lw=2.3)
                    ax.scatter(v,j+dy,color=color,s=48,zorder=3,marker="o" if mode=="main" else "D")
                    ax.text(col,j,f"{v:,.2f}",transform=ax.get_yaxis_transform(),ha="right",
                            va="center",fontsize=11,color=color)
            ax.set_yticks(range(len(REGIONS)),[v[0] for v in REGIONS.values()],fontsize=13)
            ax.set_ylim(len(REGIONS)-.5,-.5)
            ax.locator_params(axis="x",nbins=4,integer=True)
            ax.tick_params(length=0,pad=7,colors=ink)
            ax.spines[:].set_visible(False)
            ax.grid(axis="y",color="#e7edf2")
            ax.set_axisbelow(True)
            ax.margins(x=.08)
        fig.text(.04,.115,"主情景调整电价，湿法同时调整硫酸价。扩展情景增加药剂和燃料价格替换，预处理仅设主情景。",color=ink,fontsize=12)
        fig.text(.04,.055,"数据来自 BREX 中国基准和 CN_SCENARIO 2024 价格表。单耗为假设，各图横轴刻度不同，请在同一路线内比较地区。",color=muted,fontsize=11)
        for ext in ("png","svg"):
            fig.savefig(OUT/f"regional_costs.{ext}",dpi=180)

def report(rows):
    lines = ["# BREX 国内地区情景估算", "",
        "NMC811，年处理 1 万吨。单位为美元/吨进料。按列比较地区，湿法以黑粉计，另两列以电池包计。用量为假设，详见 [参数与口径](../README.zh-CN.md)。", "",
        "|地区|预处理|湿法主情景|湿法扩展|火法主情景|火法扩展|",
        "|---|---:|---:|---:|---:|---:|"]
    values = {(r["region"],r["route"],r["mode"]):r["lcop_usd_t"] for r in rows}
    plot_costs(values)
    lines[4:4] = ["![五地处理成本](regional_costs.png)", "", "[矢量图](regional_costs.svg)", ""]
    for code,title in [("base","中国校准值")]+[(k,v[0]) for k,v in REGIONS.items()]:
        costs=[values[code,route,"base" if code=="base" else mode] for route,mode in
            [("pre","main"),("hydro","main"),("hydro","expanded"),("pyro","main"),("pyro","expanded")]]
        lines.append("|"+title+"|"+"|".join(f"{v:.2f}" for v in costs)+"|")
    lines += ["","主情景替换电价，湿法同时替换硫酸价。扩展情景另按假设药剂和燃料清单替换。预处理不另设扩展情景。", "",
        "## 扩展情景相对中国校准值的变化（美元/吨进料）","",
        "|地区|路线|电|硫酸|烧碱|熟石灰|天然气|合计|","|---|---|---:|---:|---:|---:|---:|---:|"]
    for r in rows:
        if r["mode"]!="expanded":
            continue
        d=r["delta_usd_t"]
        label="湿法" if r["route"]=="hydro" else "火法"
        parts=[f"{d[k]:+.2f}" if k in d else "—" for k in BASE]
        lines.append(f"|{REGIONS[r['region']][0]}|{label}|"+'|'.join(parts)+f"|{sum(d.values()):+.2f}|")
    lines += ["",f"共核验 {len(rows)} 个模型。OpenPyTEA 与基准加逐项价差的最大偏差为 {max(abs(r['error_usd_t']) for r in rows):.2g} 美元/吨。此校验仅验证计算一致性。"]
    (OUT/"comparison.md").write_text("\n".join(lines)+"\n",encoding="utf8")

if __name__=="__main__":
    main()
