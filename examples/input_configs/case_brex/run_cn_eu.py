"""Build and reconcile all BREX scenarios from the two price libraries."""
import argparse
from collections import Counter, defaultdict
from copy import deepcopy
import hashlib
import html
import json
from pathlib import Path

from openpytea.io import _build_equipment_list, _build_plant
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from run_regions import HERE, ROOT, ROUTES, BASE, FX, TONNES, make_plant, save

OUT = HERE / "cn_eu"
ITEMS = {"硫酸":"acid", "NaOH":"caustic", "氢氧化钙":"lime", "天然气":"gas"}
LABELS = {"pre":"预处理", "hydro":"湿法", "pyro":"火法"}
GAS_KWH_KG = 13.9
CN_110 = {"110千伏", "110(66)千伏", "110-220千伏以下", "110千伏-220千伏(不含)"}


def records(book, sheet):
    for i, row in enumerate(book[sheet].values, 1):
        if i > 5 and row:
            yield i, row


def quote(value, unit, cell, usd_factor, status, source=None):
    return dict(value=value, unit=unit, cell=cell, usd=value*usd_factor, status=status, source=source)


def read_inputs(cn_path, eu_path):
    cases = []
    cn = load_workbook(cn_path, read_only=True, data_only=True)
    inputs = defaultdict(dict)
    tariffs = defaultdict(list)
    for i,r in records(cn,"价格汇总"):
        if r[1] in ITEMS:
            assert r[8]=="CNY/kg"
            key=(r[4],r[6])
            item=ITEMS[r[1]]
            assert item not in inputs[key]
            inputs[key][item]=quote(r[7],r[8],f"价格汇总!H{i}",1/FX,f"{r[16]} / {r[17]}",r[33])
        elif r[1]=="工业/商业电价":
            assert r[8]=="CNY/kWh"
            tariffs[r[4],r[6]].append(dict(area=r[5], band=" / ".join(str(x or "未注明") for x in r[12:15]),
                power=quote(r[7],r[8],f"价格汇总!H{i}",1/FX,f"{r[15]} / {r[16]} / 基准覆盖{r[26]}天",r[33]),
                match=r[13]=="两部制" and r[14] in CN_110,
                priority=(r[12]!="工商业用电",r[12]!="大工业用电",-(r[26] or 0),i)))
    cn.close()
    for (province,year),materials in sorted(inputs.items()):
        ts=tariffs[province,year]
        selected=min((t for t in ts if t["match"]),key=lambda t:t["priority"],default=None)
        for tariff in ts or [dict(area=province,band="原表无电价",power=None)]:
            cases.append(dict(library="CN",year=year,region=province,area=tariff["area"],
                band=tariff["band"],selected=tariff is selected or not ts, index_missing=selected is None,
                prices=dict(materials,power=tariff["power"])))
        if ts and selected is None:
            cases.append(dict(library="CN",year=year,region=province,area=ts[0]["area"],
                band="缺两部制110 kV档",selected=True,index_missing=True,prices=dict(materials,power=None)))

    eu=load_workbook(eu_path,read_only=True,data_only=True)
    metadata={}
    for _,r in records(eu,"情景总表"):
        if len(r)>5 and isinstance(r[3],int):
            metadata[r[0]]=(r[1],r[2],r[3],r[5])
    eu_materials=defaultdict(dict)
    for i,r in records(eu,"物料价格明细"):
        if r[4] not in ITEMS:
            continue
        key=ITEMS[r[4]]
        assert key not in eu_materials[r[0]]
        if r[10] is not None and r[10]>0:
            assert r[19]==("EUR/kWh" if key=="gas" else "EUR/kg")
            eu_materials[r[0]][key]=quote(r[10],r[19],f"物料价格明细!K{i}",
                metadata[r[0]][3]*(GAS_KWH_KG if key=="gas" else 1),r[11],r[14])
    counts=Counter()
    for i,r in records(eu,"能源半年与年价"):
        if r[4]!="电力":
            continue
        name,code,year,usd=metadata[r[0]]
        counts[r[0]]+=1
        assert r[12]=="EUR/kWh"
        p=quote(r[11],r[12],f"能源半年与年价!L{i}",usd,
            " / ".join(str(r[j] or "") for j in (13,14,15,21)),r[18]) if r[11] and r[11]>0 else None
        cases.append(dict(library="EU",year=year,region=name,area=code,band=r[5],
            selected=r[5]=="ID",index_missing=r[5]=="ID" and p is None,prices=dict(eu_materials[r[0]],power=p)))
    eu.close()
    assert len(counts)==len(metadata)==204 and set(counts.values())=={7}
    assert len(inputs)==124 and sum(map(len,tariffs.values()))==476
    return cases


def compute(cases):
    results=[]
    projects=defaultdict(list)
    max_error=0
    for case_id,c in enumerate(cases,1):
        for route,(feed,baseline,_,usage) in ROUTES.items():
            for mode in (("main",) if route=="pre" else ("main","expanded")):
                eligible=set(usage) if mode=="expanded" else {"power","acid"} & set(usage) if route=="hydro" else {"power"}
                prices={k:BASE[k]/FX for k in usage}
                deltas={}
                fallback=[]
                for k in sorted(eligible):
                    if c["prices"].get(k) is None:
                        fallback.append(k)
                    else:
                        prices[k]=c["prices"][k]["usd"]
                        deltas[k]=usage[k]*(prices[k]-BASE[k]/FX)
                name=f"{c['library']}_{c['year']}_{case_id:04d}_{route}_{mode}"
                entry=make_plant(name,route,{k:v*FX for k,v in prices.items()})
                plant=_build_plant(deepcopy(entry),_build_equipment_list(entry))
                plant.calculate_all()
                cost=float(plant.levelized_cost)
                delta=sum(deltas.values())
                error=abs(cost-(baseline+delta))
                assert error<1e-6,(name,cost,baseline+delta)
                max_error=max(max_error,error)
                results.append(dict(id=name,case_id=case_id,library=c["library"],year=c["year"],region=c["region"],
                    area=c["area"],band=c["band"],selected=c["selected"],route=route,mode=mode,feed=feed,
                    baseline=baseline,usd_per_t=cost if c["prices"]["power"] else None,
                    reference_filled_usd_per_t=cost,delta=delta,contributions=deltas,
                    fallback=fallback,used_prices_usd=prices))
                if c["selected"]:
                    projects[c["library"],c["year"]].append(entry)
    analysis={"levelized_cost":{"run":True},"variable_opex":{"run":True}}
    for (lib,year),plants in projects.items():
        dest=OUT/"configs"/f"{lib}_{year}.json"
        save(dest,dict(project=dict(name=f"BREX {lib} {year}",description="Select power band or common reference fallback. See cn_eu/README.md."),
            active_plant=0,plants=plants,analysis=analysis,output=dict(directory=str((OUT/"run"/f"{lib}_{year}").relative_to(ROOT)),
                save_json=True, save_plots=False)))
    return results,max_error


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cn",type=Path)
    parser.add_argument("eu",type=Path)
    args=parser.parse_args()
    cases=read_inputs(args.cn,args.eu)
    save(OUT/"prices.json",dict(sources={key:dict(file=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest())
         for key,path in [("CN",args.cn),("EU",args.eu)]},cases=cases))
    rows,error=compute(cases)
    save(OUT/"all_results.json",rows)
    view(rows,error)


def view(rows,error):
    import csv
    selected=[r for r in rows if r["selected"]]
    keys=["library","year","region","area","band","route","mode","feed","baseline","usd_per_t",
        "reference_filled_usd_per_t","delta","fallback","id"]
    for stem,data in [("all_results",rows),("selected_results",selected)]:
        with (OUT/f"{stem}.csv").open("w",encoding="utf-8-sig",newline="") as f:
            w=csv.DictWriter(f,fieldnames=keys,extrasaction="ignore")
            w.writeheader()
            for r in data:
                w.writerow(dict(r,fallback=";".join(r["fallback"])))
    counts=Counter((r["library"],r["year"],r["usd_per_t"] is not None) for r in selected)
    assert len(selected)==1640
    stats=[]
    md=["# BREX 中欧情景处理成本","",
        "按年份和地区列示。下表以扩展情景为主，预处理采用主情景。成本为美元/吨进料。预处理、火法按电池包计，湿法按黑粉计。","",
        "|情景库|年份|有指定档电价的地区/全部|预处理范围|湿法范围|火法范围|",
        "|---|---|---:|---:|---:|---:|"]
    for lib in ("CN","EU"):
        for year in range(2021,2025):
            n=counts[lib,year,True]//5
            m=counts[lib,year,False]//5+n
            bins=[]
            for route in ROUTES:
                vals=sorted((r for r in selected if r["library"]==lib and r["year"]==year and r["route"]==route
                    and (route=="pre" or r["mode"]=="expanded") and r["usd_per_t"] is not None),key=lambda r:r["usd_per_t"])
                bins.append((vals[0], vals[-1]) if vals else None)
            span=[f"{b[0]['usd_per_t']:,.2f}–{b[1]['usd_per_t']:,.2f}" if b else "—" for b in bins]
            md.append(f"|{lib}|{year}|{n}/{m}|"+'|'.join(span)+"|")
            stats.append((lib,year,bins))
    md += ["","范围按指定档位有电价的地区计算，部分药剂和燃料缺价时沿用共同参考。缺电地区仅在明细的参考估算列保留模拟值。","","## 各年最低值（指定档位有电价）","",
        "|情景库|年份|预处理|湿法|火法|","|---|---|---|---|---|"]
    for lib,year,bins in stats:
        md.append(f"|{lib}|{year}|"+'|'.join(f"{b[0]['region']} {b[0]['usd_per_t']:,.2f}" if b else "—" for b in bins)+"|")
    md += ["",f"共核算 {len(rows)} 条路线情景，含原表缺电行的参考估算。OpenPyTEA 与逐项价差公式最大偏差 {error:.2g} 美元/吨。",
           "", "完整明细见 [筛选页面](comparison.html)、[指定档位 CSV](selected_results.csv)、[全部档位 CSV](all_results.csv)。"]
    (OUT/"summary.md").write_text("\n".join(md)+"\n",encoding="utf-8")
    html_view(rows)


def html_view(rows):
    payload=json.dumps([[r[k] for k in ("library","year","region","area","band","route","mode",
        "usd_per_t","reference_filled_usd_per_t","delta","fallback","selected")] for r in rows],
        ensure_ascii=False).replace("<","\\u003c")
    template=Path(__file__).with_name("cn_eu_view.html").read_text(encoding="utf-8")
    (OUT/"comparison.html").write_text(template.replace("__RESULTS__",payload),encoding="utf-8")


if __name__=="__main__":
    main()
