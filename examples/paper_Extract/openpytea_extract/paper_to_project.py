#!/usr/bin/env python3
"""Text-first extraction of complete-route cases into an OpenPyTEA project skeleton."""
from __future__ import annotations
import argparse, hashlib, json, os, re, sys, time, urllib.error, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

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
    if cached.exists():
        return cached.read_text(encoding="utf-8")
    url=cfg["base"]+"/chat/completions"
    content=[{"type":"text","text":user}]
    # Reserved multimodal path. The current test leaves image_paths empty.
    for image_path in image_paths or []:
        import base64, mimetypes
        mime=mimetypes.guess_type(str(image_path))[0] or "image/png"
        encoded=base64.b64encode(Path(image_path).read_bytes()).decode("ascii")
        content.append({"type":"image_url","image_url":{"url":f"data:{mime};base64,{encoded}"}})
    payload=json.dumps({"model":cfg["model"],"messages":[{"role":"system","content":system},
        {"role":"user","content":content if image_paths else user}],
        "max_tokens":cfg["max_tokens"]},ensure_ascii=False).encode()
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
    evidence=[]; counts=[]; families=[]
    for g in candidates:
        evidence.extend(g.get("evidence_paragraph_ids",[]))
        counts.extend(g.get("reported_counts",[]))
        families.extend(g.get("route_families",[]))
    merged["evidence_paragraph_ids"]=list(dict.fromkeys(evidence))
    merged["reported_counts"]=list(dict.fromkeys(counts))
    merged["route_families"]=list(dict.fromkeys(families))
    merged["related_comparison_findings"]=[{"group_id":g.get("group_id"),
        "group_name":g.get("group_name"),"evidence_paragraph_ids":g.get("evidence_paragraph_ids",[])}
        for g in candidates if g is not primary]
    return [merged]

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

def build(md,out,paragraphs,images,discovery,groups,review):
    title=next((p["text"] for p in paragraphs if p["heading"]=="Document"),"Paper cases")
    plants=[]; manifest_groups=[]
    for group in groups:
        record={"group":{k:v for k,v in group.items() if k not in ("routes","_paragraphs_sent")},
                "routes":group.get("routes",[])}
        manifest_groups.append(record)
        for i,r in enumerate(group.get("routes",[]),1):
            rid=r.get("route_id") or f"{group.get('group_id','group')}_route_{i:02d}"
            plants.append({"name":f"{group.get('group_id','group')}__{rid}__{r.get('route_name') or r.get('route_family') or ''}"[:180],
                "equipment":[],"plant":{"plant_name":r.get("route_name") or rid,"process_type":None,
                "country":None,"region":None,"currency":None,"plant_products":{},
                "variable_opex_inputs":{}}})
    project={"project":{"name":title,"description":"Text-only case extraction. See case_manifest.json. "
             "Missing fields are intentional. This project skeleton is not guaranteed runnable."},
        "active_plant":0,"plants":plants,
        "analysis":{"levelized_cost":{"run":False},"variable_opex":{"run":False},
        "sensitivity":{"run":False},"tornado":{"run":False},"monte_carlo":{"run":False}},
        "output":{"directory":"outputs/paper_extraction","save_json":True,"save_plots":False}}
    manifest={"source_markdown":str(md),"source_sha256":hashlib.sha256(md.read_bytes()).hexdigest(),
        "extraction_mode":"text_only","image_understanding":"skipped",
        "images":images,"economic_scenarios_applied":False,"project_not_guaranteed_runnable":True,
        "discovery":discovery,"groups":manifest_groups,"audit":review}
    dump(out/"project.json",project);dump(out/"case_manifest.json",manifest)
    report=["# 案例识别报告", "",f"来源：{md.name}",
        "本轮只处理正文文字和图注，未向 API 发送图片。这里只识别完整路线案例，不提取单一模块比较，不展开地区和年份经济情景。project.json 是字段映射骨架，缺失字段有意留空，当前不保证可运行。",""]
    for group in manifest_groups:
        g=group["group"];report += [f"## {g.get('group_name') or g.get('group_id')}",""]
        for key,label in [("held_conditions","对比条件"),("route_families","路线类别"),
            ("explicit_route_configurations","明确命名的路线配置"),("reported_counts","论文报告的数量"),
            ("evidence_paragraph_ids","证据段落")]:
            if g.get(key):report.append(f"- {label}：{json.dumps(g[key],ensure_ascii=False)}")
        for r in group["routes"]:
            report += ["",f"### {r.get('route_name') or r.get('route_family') or r.get('route_id')}","",
                f"识别状态：{r.get('configuration_status','未注明')}"]
            seq=r.get("full_sequence",[])
            if seq:report.append("流程："+ " → ".join(map(str,seq)))
            if r.get("missing_fields"):report.append("缺失字段："+", ".join(map(str,r["missing_fields"])))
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
    a=ap.parse_args()
    if not a.markdown.is_file():ap.error(f"Markdown not found: {a.markdown}")
    md=a.markdown.resolve();out=a.output.resolve();out.mkdir(parents=True,exist_ok=True)
    paras,images=parse_md(md)
    dump(out/"parsed_paper.json",{"source":str(md),"paragraphs":paras,"images":images,
        "image_mode":"skipped"})
    cfg=config(a.env.resolve())
    print(f"Parsed {len(paras)} paragraphs and indexed {len(images)} images. Image calls are disabled.")
    print("API call 1/3: discover complete-route comparison groups")
    found=discover(paras,cfg,out);dump(out/"discovery.json",found)
    candidates=canonical_groups(found)
    extracted=[]
    for i,g in enumerate(candidates,1):
        print(f"API call 2/3: extract group {i}/{len(candidates)} {g.get('group_name',g.get('group_id',''))}")
        extracted.append(extract_group(g,paras,cfg,out,i))
        dump(out/"extracted_groups.json",extracted)
    print("API call 3/3: audit extracted route groups")
    checked=audit(extracted,paras,cfg,out);dump(out/"audit.json",checked)
    build(md,out,paras,images,found,extracted,checked)
    print(f"Done. Review {out/'cases.md'}")
    print(f"Project skeleton at {out/'project.json'}")
if __name__=="__main__":
    try:main()
    except Exception as exc:
        print(f"ERROR: {exc}",file=sys.stderr);sys.exit(1)
