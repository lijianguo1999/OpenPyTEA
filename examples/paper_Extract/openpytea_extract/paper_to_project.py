#!/usr/bin/env python3
"""Text-first extraction of complete-route cases into an OpenPyTEA project skeleton."""
from __future__ import annotations
import argparse, hashlib, json, os, re, sys, time, urllib.error, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ROUTE_ZH = {
    "Pretreatment followed by hydrometallurgy": "预处理后接湿法冶金",
    "Direct pyrometallurgy of battery packs": "电池包直接火法冶金",
    "Pretreatment followed by pyrometallurgy of black mass": "预处理后接黑粉火法冶金",
}
MISSING_ZH = {
    "Named compatible technology configurations and their full sequences": "具体兼容技术组合及完整工艺顺序",
    "Selected pretreatment combination and component technologies": "所选预处理组合及其技术选项",
    "Chemistry and capacity for a controlled comparison": "可进行同条件比较的电池化学体系和产能",
    "Functional unit": "功能单位",
    "Route-specific saleable products, waste-treatment details, equipment, variable inputs, capital inputs, operating inputs, and metric values": "路线专属可销售产品、废物处理、设备、变动投入、资本投入、运营投入和指标值",
}

def route_zh(name):
    return ROUTE_ZH.get(name, name or "未命名完整路线")

def missing_zh(value):
    return MISSING_ZH.get(value, value)

def env_values(path):
    result = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line=line.strip()
            if line and not line.startswith("#") and "=" in line:
                k,v=line.split("=",1); result[k.strip()]=v.strip().strip('"').strip("'")
    return result

def config(path):
    e=env_values(path)
    get=lambda k,d="":os.environ.get(k,e.get(k,d))
    key=get("AICODEMIRROR_API_KEY")
    if not key: raise RuntimeError(f"Missing AICODEMIRROR_API_KEY in {path} or environment")
    return {"key":key,"base":get("AICODEMIRROR_BASE_URL","https://api.aicodemirror.net/v1").rstrip("/"),
            "model":get("AICODEMIRROR_MODEL","gpt-6-astra"),
            "max_tokens":int(get("AICODEMIRROR_MAX_TOKENS","4096")),
            "timeout":int(get("AICODEMIRROR_TIMEOUT_SECONDS","180"))}

def parse_md(path):
    raw=path.read_text(encoding="utf-8",errors="replace")
    images=[]
    def replace(m):
        iid=f"IMG{len(images)+1:03d}"
        images.append({"id":iid,"alt":m.group(1),"uri":m.group(2),"status":"skipped"})
        return f"[{iid}: image skipped]"
    clean=re.sub(r"!\[([^]]*)\]\(([^)]+)\)",replace,raw)
    paragraphs=[]; heading="Document"; buf=[]; start=1
    def flush(end):
        nonlocal buf,start
        text=" ".join(x.strip() for x in buf if x.strip()).strip()
        if text: paragraphs.append({"id":f"P{len(paragraphs)+1:04d}","heading":heading,
                                     "lines":[start,end],"text":text})
        buf=[]
    for n,line in enumerate(clean.splitlines(),1):
        h=re.match(r"^#{1,6}\s+(.+?)\s*#*\s*$",line)
        if h: flush(n-1); heading=h.group(1); start=n+1
        elif not line.strip(): flush(n); start=n+1
        else:
            if not buf:start=n
            buf.append(line)
    flush(len(clean.splitlines()))
    return paragraphs,images

def dump(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

def log(out,entry):
    with (out/"api_calls.jsonl").open("a",encoding="utf-8") as f:
        f.write(json.dumps(entry,ensure_ascii=False)+"\n")

def call_api(cfg,out,call_id,system,user,image_paths=None):
    cached=out/"api_responses"/f"{call_id}.txt"
    url=cfg["base"]+"/chat/completions"
    content=[{"type":"text","text":user}]
    image_urls=[]
    for image_path in image_paths or []:
        source=str(image_path)
        if source.startswith(("http://","https://")):
            image_url=source
        else:
            import base64, mimetypes
            path=Path(image_path)
            mime=mimetypes.guess_type(str(path))[0] or "image/png"
            encoded=base64.b64encode(path.read_bytes()).decode("ascii")
            image_url=f"data:{mime};base64,{encoded}"
        image_urls.append(image_url)
        content.append({"type":"image_url","image_url":{"url":image_url}})
    payload=json.dumps({"model":cfg["model"],"messages":[{"role":"system","content":system},
        {"role":"user","content":content if image_paths else user}],
        "max_tokens":cfg["max_tokens"]},ensure_ascii=False).encode()
    request_hash=hashlib.sha256(payload).hexdigest()
    hash_path=out/"api_responses"/f"{call_id}.request.sha256"
    if cached.exists() and hash_path.exists() and hash_path.read_text().strip()==request_hash:
        return cached.read_text(encoding="utf-8")
    req=urllib.request.Request(url,data=payload,method="POST",headers={
        "Content-Type":"application/json","Authorization":"Bearer "+cfg["key"],
        "User-Agent":"OpenPyTEA-Paper-Extractor/0.1"})
    for attempt in range(3):
        started=time.time()
        try:
            with urllib.request.urlopen(req,timeout=cfg["timeout"]) as res: body=res.read()
            obj=json.loads(body); text=obj["choices"][0]["message"]["content"]
            if isinstance(text,list): text="".join(x.get("text","") for x in text if isinstance(x,dict))
            (out/"api_responses"/f"{call_id}.txt").parent.mkdir(parents=True,exist_ok=True)
            (out/"api_responses"/f"{call_id}.txt").write_text(text,encoding="utf-8")
            hash_path.write_text(request_hash+"\n",encoding="ascii")
            log(out,{"id":call_id,"model":cfg["model"],"url":url,
                "request_sha256":hashlib.sha256(payload).hexdigest(),
                "response_sha256":hashlib.sha256(body).hexdigest(),
                "seconds":round(time.time()-started,2),"usage":obj.get("usage"),"status":"ok"})
            return text
        except Exception as exc:
            detail=str(exc)
            if isinstance(exc,urllib.error.HTTPError):
                try: detail += " "+exc.read().decode("utf8","replace")[:1000]
                except Exception: pass
            log(out,{"id":call_id,"url":url,"status":"error","error":detail[:1400]})
            if attempt==2: raise RuntimeError(f"{call_id} failed after retries: {detail}") from exc
            time.sleep(2**attempt)

def parse_response(text):
    text=re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$","",text.strip(),flags=re.I)
    try:return json.loads(text)
    except json.JSONDecodeError:
        m=re.search(r"\{.*\}",text,re.S)
        if not m:raise
        return json.loads(m.group())

def route_relevant(paragraphs):
    headings={"Abstract","TEA of recycling routes","Technology combinations and scenario analysis",
              "Platform structure and study scenarios","Techno-economic calculations"}
    rx=re.compile(r"complete route|complete recycling route|hydrometallurg|pyrometallurg|"
                  r"route scenarios|24 pretreatment|pretreatment.*combinations|"
                  r"smelting without lithium|sulfuric acid leaching and solvent extraction",re.I)
    selected=[p for p in paragraphs if p["heading"] in headings or rx.search(p["text"])]
    return sorted({p["id"]:p for p in selected}.values(),key=lambda p:int(p["id"][1:]))

def json_only():
    return "Return exactly one valid JSON object. Do not use markdown fences or add prose."

def discover(paragraphs,cfg,out):
    paras=route_relevant(paragraphs)
    sysmsg=("You identify end-to-end recycling route comparisons in TEA papers. "
            "Exclude standalone unit-module comparisons. Do not invent route members. "+json_only())
    prompt="""Find route-level comparison groups. Distinguish route families from individually named
complete configurations. State controlled conditions, evidence paragraph IDs, reported combination
counts, and details unavailable without figures. Do not expand regional or year price scenarios.
Schema: {"paper_title":"","comparison_groups":[{"group_id":"","group_name":"",
"held_conditions":[],"route_families":[],"explicit_route_configurations":[],
"reported_counts":[],"evidence_paragraph_ids":[],"image_evidence_needed":[],
"missing_route_identity_details":[]}],"excluded_module_comparisons":[],"notes":[]}
SOURCE EXCERPTS
"""+"\n\n".join(f"[{p['id']} section={p['heading']} lines={p['lines']}] {p['text']}" for p in paras)
    return parse_response(call_api(cfg,out,"01_discover",sysmsg,prompt))

def extract_group(g,paragraphs,cfg,out,index):
    ids=set(g.get("evidence_paragraph_ids",[]))
    evidence=[p for p in route_relevant(paragraphs) if not ids or p["id"] in ids]
    # Keep route-count/method paragraphs even if discovery missed an ID.
    evidence += [p for p in route_relevant(paragraphs) if p not in evidence and
                 re.search(r"24 pretreatment|complete recycling route|smelting without lithium|"
                           r"sulfuric acid leaching and solvent extraction",p["text"],re.I)]
    evidence=sorted({p["id"]:p for p in evidence}.values(),key=lambda p:int(p["id"][1:]))
    sysmsg=("Extract only complete end-to-end routes, not unit operations. A family or count is not "
            "a named route configuration. Use null for unknown values and say when identities cannot "
            "be recovered from text. Never fabricate. "+json_only())
    prompt=f"""Extract comparison group {g.get('group_id')} using only evidence below.
DISCOVERY CANDIDATE
{json.dumps(g,ensure_ascii=False)}
If the paper gives only a family/count, return a family-level record with status
members_not_identifiable_from_text, not invented rows.
Schema: {{"group_id":"","group_title":"","comparison_basis":{{"feedstock":null,"chemistry":null,
"capacity":null,"functional_unit":null}},"routes":[{{"route_id":"","route_name":"",
"route_family":"","configuration_status":"","full_sequence":[],"feed":null,"intermediates":[],
"saleable_products":[],"waste_treatment":[],"reported_metrics":{{}},"equipment_inputs":{{}},
"variable_inputs":{{}},"capital_inputs":{{}},"operating_inputs":{{}},"missing_fields":[],
"evidence":[{{"paragraph_id":"","lines":[],"claim":""}}]}}],"unresolved_questions":[]}}
Do not enumerate region/year economic cases. Text-only mode is active.
SOURCE
"""+"\n\n".join(f"[{p['id']} {p['heading']} lines={p['lines']}] {p['text']}" for p in evidence)
    result=parse_response(call_api(cfg,out,f"02_extract_routes_v2_{index:02d}",sysmsg,prompt))
    result["_paragraphs_sent"]=[p["id"] for p in evidence]
    return result

def canonical_groups(found):
    """Collapse overlapping route-level outcome comparisons to one route inventory."""
    candidates=found.get("comparison_groups",[])
    if not candidates:return []
    primary=next((g for g in candidates if any("24" in str(x) for x in g.get("reported_counts",[]))),candidates[0])
    # Keep side comparisons as findings in the manifest, not duplicate route plants.
    merged=dict(primary)
    evidence=[]; families=[]
    for g in candidates:
        evidence.extend(g.get("evidence_paragraph_ids",[]))
        families.extend(g.get("route_families",[]))
    merged["evidence_paragraph_ids"]=list(dict.fromkeys(evidence))
    source_counts=" ".join(str(x) for g in candidates for x in g.get("reported_counts",[]))
    count_patterns=[r"24 pretreatment[–-]hydrometallurgy combinations",
                    r"8 direct pyrometallurgy combinations",
                    r"56 pretreatment[–-]pyrometallurgy combinations"]
    merged["reported_counts"]=[m.group(0) for pattern in count_patterns
        if (m:=re.search(pattern,source_counts,re.I))]
    merged["route_families"]=list(dict.fromkeys(families))
    merged["related_comparison_findings"]=[{"group_id":g.get("group_id"),
        "group_name":g.get("group_name"),"evidence_paragraph_ids":g.get("evidence_paragraph_ids",[])}
        for g in candidates if g is not primary]
    return [merged]

def inspect_route_images(groups,images,md,cfg,out):
    mentions=" ".join(json.dumps(g.get("image_evidence_needed",[]),ensure_ascii=False) for g in groups)
    ids=list(dict.fromkeys(re.findall(r"IMG\d{3}",mentions)))
    by_id={x["id"]:x for x in images}
    selected=[by_id[x] for x in ids if x in by_id]
    findings=[]
    for offset in range(0,len(selected),3):
        batch=selected[offset:offset+3];refs=[];urls=[]
        for item in batch:
            uri=item["uri"]
            source=uri if uri.startswith(("http://","https://")) else str((md.parent/uri).resolve())
            refs.append({"id":item["id"],"alt":item["alt"],"source_uri":uri});urls.append(source)
        prompt=("Inspect only complete-route flows, end-to-end route labels and figure codes. Do not "
                "estimate unreadable values or treat module panels as complete routes. Return JSON "
                "with image IDs, visible route sequences, labels and uncertainties. References follow.\n"+
                json.dumps(refs,ensure_ascii=False))
        result=parse_response(call_api(cfg,out,f"01b_figures_{offset//3+1:02d}",
            "You read scientific figures carefully. Report only visibly supported information. "+json_only(),
            prompt,urls))
        findings.append(result)
    return findings

def audit(groups,paragraphs,cfg,out):
    ids={ev.get("paragraph_id") for g in groups for r in g.get("routes",[])
         for ev in r.get("evidence",[]) if ev.get("paragraph_id")}
    evidence=[p for p in route_relevant(paragraphs) if p["id"] in ids or
              re.search(r"24 pretreatment|420 scenarios|In standalone hydrometallurgical",p["text"],re.I)]
    sysmsg=("Audit case extraction against source text. Reject unsupported configurations, "
            "module-level false positives, and missing full route families. Do not invent. "+json_only())
    prompt="""Check extracted cases against source. Report unsupported or missed route identities,
whether route members can be enumerated from text, missing technical/economic inputs, and figures
needed for a complete enumeration. Do not silently edit.
Schema: {"audit_status":"pass|needs_review","route_configuration_completeness":
"complete|partial|cannot_determine","supported_route_families":[],"corrections_required":[],
"image_followup_required":[],"checks":[]}
EXTRACTED
"""+json.dumps(groups,ensure_ascii=False)+"\nSOURCE\n"+"\n".join(
    f"[{p['id']} {p['heading']} lines={p['lines']}] {p['text']}" for p in evidence)
    return parse_response(call_api(cfg,out,"03_audit",sysmsg,prompt))

def local_audit(groups,paragraphs):
    """Quick source consistency checks when an interrupted run is resumed."""
    source=" ".join(p["text"] for p in route_relevant(paragraphs))
    routes=[r for g in groups for r in g.get("routes",[])]
    families=list(dict.fromkeys(r.get("route_family") for r in routes if r.get("route_family")))
    counts_ok=all(x in source for x in ("24 pretreatment", "8 direct", "56 pretreatment"))
    checks=[f"Extracted {len(routes)} family-level route records without inventing individual configurations.",
            "Source text contains the reported 24, 8, and 56 route-combination counts." if counts_ok
            else "Could not verify all reported route-combination counts in source text."]
    return {"audit_status":"needs_review","audit_method":"local consistency checks; final API audit skipped",
        "route_configuration_completeness":"partial","supported_route_families":families,
        "corrections_required":[],"checks":checks,
        "image_followup_required":["Inspect route flow and technology-code figures to enumerate the 24, 8, and 56 configurations."]}

def build(md,out,paragraphs,images,discovery,groups,review):
    title=next((p["text"] for p in paragraphs if p["heading"]=="Document"),"Paper cases")
    plants=[]; manifest_groups=[]
    template=json.loads((ROOT/"examples/input_configs/case_study_1/project.json").read_text(encoding="utf-8"))
    for group in groups:
        candidate=group.get("_discovery_candidate",{})
        group_meta={k:v for k,v in group.items() if k not in ("routes","_paragraphs_sent","_discovery_candidate")}
        group_meta["discovery_candidate"]=candidate
        record={"group":group_meta,
                "routes":[]}
        manifest_groups.append(record)
        for i,r in enumerate(group.get("routes",[]),1):
            rid=r.get("route_id") or f"{group.get('group_id','group')}_route_{i:02d}"
            r["project_plant_index"]=len(plants)
            operating=r.get("operating_inputs",{}) or {}
            count=(r.get("reported_metrics",{}) or {}).get("reported_configuration_count")
            family_name=route_zh(r.get("route_name") or r.get("route_family"))
            plant_name=f"{family_name}（路线族，共 {count} 种组合）" if count else family_name
            plant={"plant_name":plant_name,"process_type":None,"country":None,"region":None,
                "interest_rate":operating.get("interest_rate"),
                "project_lifetime":operating.get("project_lifetime_years"),
                "plant_utilization":None,"tax_rate":None,"operator_hourly_rate":None,
                "plant_products":{},"variable_opex_inputs":{},"operators_hired":None,
                "additional_capex_cost":None,"additional_capex_years":None}
            plants.append({"name":f"{group.get('group_id','group')}__{rid}__{family_name}"[:180],
                "equipment":[],"plant":plant})
            record["routes"].append(r)
    counts=list(dict.fromkeys(count for g in groups
        for count in g.get("_discovery_candidate",{}).get("reported_counts",[])
        if re.match(r"^(24 pretreatment|8 direct|56 pretreatment)",count)))
    description=("论文文本识别到的完整路线族："+"；".join(counts)+
        "。当前 plant 表示路线族，具体组合成员和缺失字段见同目录 case_manifest.json。"
        "缺少设备、产量及消耗等必要数据，因此当前输入结构符合模板，但数据尚不足以计算。")
    analysis=json.loads(json.dumps(template["analysis"]))
    analysis["additional_capex"]=False
    for key,block in analysis.items():
        if isinstance(block,dict) and "run" in block:
            block["run"]=False
        if key=="sensitivity": block["cases"]=[]
        if isinstance(block,dict) and "plants" in block: block["plants"]=[]
    output=json.loads(json.dumps(template["output"]))
    output.update({"save_json":True,"save_plots":False})
    project={"project":{"name":title,"description":description},
        "active_plant":0,"plants":plants,"analysis":analysis,"output":output}
    manifest={"source_markdown":str(md),"source_sha256":hashlib.sha256(md.read_bytes()).hexdigest(),
        "extraction_mode":"text_only","image_understanding":"skipped",
        "images":images,"economic_scenarios_applied":False,"project_not_guaranteed_runnable":True,
        "discovery":discovery,"groups":manifest_groups,"audit":review}
    dump(out/"project.json",project);dump(out/"case_manifest.json",manifest)
    report=["# 案例识别报告", "",f"来源：{md.name}",
        "本轮只处理正文文字和图注，未向 API 发送图片。只识别完整路线案例，不提取单一模块比较，也不展开地区和年份经济情景。project.json 保持 OpenPyTEA 项目 schema。路线细节、来源证据和缺失字段保存在同目录 case_manifest.json。当前只识别到路线族层级，不能代表所有具体配置。",""]
    for group in manifest_groups:
        g=group["group"];report += ["## 论文完整路线配置对比",""]
        candidate=g.get("discovery_candidate",{})
        if candidate.get("reported_counts"):
            counts=[]
            for count in candidate["reported_counts"]:
                count=count.replace("pretreatment–hydrometallurgy combinations","种预处理—湿法冶金组合")
                count=count.replace("direct pyrometallurgy combinations","种直接火法冶金组合")
                count=count.replace("pretreatment–pyrometallurgy combinations","种预处理—火法冶金组合")
                counts.append(count)
            report.append("论文报告的完整路线组合数量："+"；".join(counts))
        if candidate.get("related_comparison_findings"):
            report.append("相关的完整路线比较分析已并入本组，避免为同一批路线重复生成案例。")
        for key,label in [("held_conditions","对比条件"),("route_families","路线类别"),
            ("explicit_route_configurations","明确命名的路线配置"),("reported_counts","论文报告的数量"),
            ("evidence_paragraph_ids","证据段落")]:
            if g.get(key):report.append(f"- {label}：{json.dumps(g[key],ensure_ascii=False)}")
        for r in group["routes"]:
            report += ["",f"### {route_zh(r.get('route_name') or r.get('route_family') or r.get('route_id'))}","",
                f"识别状态：{r.get('configuration_status','未注明')}"]
            seq=r.get("full_sequence",[])
            if seq:report.append("流程："+ " → ".join(map(str,seq)))
            if r.get("missing_fields"):report.append("缺失字段："+"；".join(missing_zh(x) for x in r["missing_fields"]))
            for ev in r.get("evidence",[]):report.append(
                f"来源 {ev.get('paragraph_id')} 行 {ev.get('lines')}：{ev.get('claim','')}")
    report += ["","## 复核", "",f"- 状态：{review.get('audit_status','未知')}",
        f"- 路线配置完整度：{review.get('route_configuration_completeness','未知')}"]
    report += [f"- 待补图：{x}" for x in review.get("image_followup_required",[])]
    report += [f"- 待核查：{x}" for x in review.get("corrections_required",[])]
    (out/"cases.md").write_text("\n".join(report)+"\n",encoding="utf-8")

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("markdown",type=Path);ap.add_argument("--output",type=Path,required=True)
    ap.add_argument("--env",type=Path,default=ROOT/".env")
    ap.add_argument("--include-images",action="store_true",
                    help="Experimental figure pass. Sends only images cited during route discovery.")
    ap.add_argument("--resume",action="store_true",
                    help="Reuse discovery and extraction results already saved for this paper.")
    a=ap.parse_args()
    if not a.markdown.is_file():ap.error(f"Markdown not found: {a.markdown}")
    md=a.markdown.resolve();out=a.output.resolve();out.mkdir(parents=True,exist_ok=True)
    paras,images=parse_md(md)
    dump(out/"parsed_paper.json",{"source":str(md),"paragraphs":paras,"images":images,
        "image_mode":"skipped"})
    cfg=config(a.env.resolve())
    print(f"Parsed {len(paras)} paragraphs and indexed {len(images)} images. Image calls are disabled.")
    print("API call 1/3: discover complete-route comparison groups")
    if a.resume and (out/"discovery.json").exists():
        found=json.loads((out/"discovery.json").read_text(encoding="utf-8"))
        print("Reusing saved discovery result.")
    else:
        found=discover(paras,cfg,out);dump(out/"discovery.json",found)
    candidates=canonical_groups(found)
    figure_findings=[]
    if a.include_images:
        print("API call 1b: inspect route-related figures")
        figure_findings=inspect_route_images(candidates,images,md,cfg,out)
        dump(out/"image_findings.json",figure_findings)
        for group in candidates:
            group["image_findings"]=figure_findings
    extracted=[]
    saved=out/"extracted_groups.json"
    if a.resume and saved.exists():
        prior=json.loads(saved.read_text(encoding="utf-8"))
        if {x.get("group_id") for x in prior}=={x.get("group_id") for x in candidates}:
            extracted=prior
            print("Reusing saved route extraction result.")
    for i,g in enumerate(candidates[len(extracted):],len(extracted)+1):
        print(f"API call 2/3: extract group {i}/{len(candidates)} {g.get('group_name',g.get('group_id',''))}")
        extracted.append(extract_group(g,paras,cfg,out,i))
        extracted[-1]["_discovery_candidate"]=g
        dump(out/"extracted_groups.json",extracted)
    for result,g in zip(extracted,candidates):
        result["_discovery_candidate"]=g
    print("API call 3/3: audit extracted route groups")
    if a.resume and (out/"audit.json").exists():
        checked=json.loads((out/"audit.json").read_text(encoding="utf-8"))
        print("Reusing saved audit result.")
    elif a.resume:
        print("Final API audit was interrupted. Running local consistency checks.")
        checked=local_audit(extracted,paras);dump(out/"audit.json",checked)
    else:
        checked=audit(extracted,paras,cfg,out);dump(out/"audit.json",checked)
    build(md,out,paras,images,found,extracted,checked)
    print(f"Done. Review {out/'cases.md'}")
    print(f"Detailed route-family project JSON at {out/'project.json'}")
if __name__=="__main__":
    try:main()
    except Exception as exc:
        print(f"ERROR: {exc}",file=sys.stderr);sys.exit(1)
