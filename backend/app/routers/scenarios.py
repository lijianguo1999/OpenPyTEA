import asyncio
from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field, ConfigDict
from app.extraction.service import Service
from app.scenarios.catalog import catalog
from app.scenarios.service import prepare, preview, start_batch, export
from app.scenarios.summary import generate_summary
from .extractions import svc

router = APIRouter()


class Quote(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    value: float
    unit: str
    note: str = ""


class Selection(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    id: str
    region: str = ""
    year: int | None = None
    fx: dict[str, float] = {}
    fx_note: str = ""
    quotes: dict[str, str] = {}
    overrides: dict[str, Quote] = {}
    proxies: dict[str, str] = {}
    retain_base: bool = False
    auto_match: bool = False


class Reference(BaseModel):
    """Optional paper totals on the original technical and currency basis."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    capex: float | None = None
    fixed_opex: float | None = None
    annual_production: float | None = None
    annual_input_costs: dict[str, float] = {}
    absolute_tolerance: float = Field(1, ge=0)


class Route(BaseModel):
    reference: Reference | None = None
    currency: str = ""
    product_unit: str = ""
    units: dict[str, str] = {}


class Finance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    interest_rate: float | None = Field(None, ge=0, le=1)
    project_lifetime: int | None = Field(None, ge=1, le=200)
    tax_rate: float | None = Field(None, ge=0, le=1)


class Batch(BaseModel):
    estimate: bool = False
    paper_id: str = ""
    version_id: str = ""
    project: dict | None = None
    indices: list[int] = Field(min_length=1)
    scenarios: list[Selection] = Field(min_length=1)
    route_details: dict[str, Route] = {}
    finance: Finance = Field(default_factory=Finance)


class SummaryRequest(BaseModel):
    language: str = Field(default="zh-CN", pattern="^(zh-CN|en)$")


@router.get("/scenarios")
async def list_catalog(s: Service = svc):
    scenarios, prices = await asyncio.to_thread(catalog)
    return {
        "scenarios": list(scenarios.values()),
        "materials": sorted({r["item"] for rows in prices.values() for r in rows}),
    }


@router.get("/scenarios/prices")
async def get_prices(id: str, s: Service = svc):
    scenarios, prices = await asyncio.to_thread(catalog)
    if id not in scenarios:
        raise HTTPException(404, "Unknown region/year")
    return prices[id]


@router.post("/scenarios/resolve")
async def review(batch: Batch, s: Service = svc):
    await asyncio.to_thread(catalog)
    _, rows, _ = prepare(batch.model_dump(exclude_none=True), s.store)
    return preview(dict(rows=rows, status="preview"))


@router.post("/scenario-runs", status_code=202)
async def run(batch: Batch, s: Service = svc):
    await asyncio.to_thread(catalog)
    data = batch.model_dump(exclude_none=True)
    return start_batch(s, data, *prepare(data, s.store))


@router.get("/scenario-runs")
async def history(s: Service = svc):
    return [
        dict(
            id=t["id"],
            created=t["created"],
            status=t["status"],
            paper_id=t["request"].get("paper_id"),
            count=len(t["rows"]),
        )
        for t in s.store.list("scenario")
    ]


@router.get("/scenario-runs/{id}")
async def result(id: str, s: Service = svc):
    return preview(s.store.get(id, "scenario"))


@router.post("/scenario-runs/{id}/summary")
async def summary(id: str, body: SummaryRequest, s: Service = svc):
    task = s.store.get(id, "scenario")
    if task.get("status") == "running":
        raise HTTPException(409, "LCOP calculation is still running.")
    if not any(row.get("status") == "completed" for row in task.get("rows", [])):
        raise HTTPException(422, "No completed LCOP results are available for a summary.")
    result = await asyncio.to_thread(generate_summary, task, body.language)
    task["summary"] = result
    task.setdefault("metadata", {})["summary"] = result
    s.store.save(task, "scenario")
    return {"id": id, "summary": result}


@router.get("/scenario-runs/{id}/export")
async def download(id: str, s: Service = svc):
    task = s.store.get(id, "scenario")
    return Response(
        await asyncio.to_thread(export, task),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="lcop-{id}.zip"'},
    )


class Completion(BaseModel):
    batch: Batch
    rev: int
    autonomous: bool = False
    instructions: str = Field(default="", max_length=4000)


@router.post("/scenarios/complete", status_code=202)
async def complete(body: Completion, s: Service = svc):
    """Resume the paper thread with the actual resolver diagnostics."""
    from app.extraction.protocol import dump

    await asyncio.to_thread(catalog)
    data = body.batch.model_dump(exclude_none=True)
    if not data["paper_id"] or data.get("project") is not None:
        raise HTTPException(422, "Completion requires an accepted paper version.")
    t = s.read(data["paper_id"], body.rev)
    if not t["versions"] or t.get("question") or t["versions"][-1]["id"] != data["version_id"]:
        raise HTTPException(409, "Respond to the pending question or reopen the latest version.")
    _, rows, _ = prepare({**data, "estimate": False}, s.store)
    summary = [
        dict(
            route=r["route"],
            region=r["scenario"]["region"],
            year=r["scenario"]["year"],
            gaps=r["gaps"],
            reference=r["reference"],
            units=data["route_details"].get(str(r["index"])),
            prices=[(d["field"], d["final"], d["source"]) for d in r["decisions"]],
        )
        for r in rows
    ]
    msg = (
        "结合情景和论文补全基础模型。保留各工厂名称、顺序和物料键。地区价格由后端应用，不改写原始价格。请核对单位和年化，报告假设。无法补齐的请说明，不能编造。"
        + body.instructions
    )
    if data.get("estimate") and t["mode"] != "strict":
        msg = (
            "使用工程估算补齐所有选中工厂，必须返回 project。以可核实论文值优先，缺项可以做有量纲、可解释的工程假设，"
            "每个估算值用 engineering_assumption 标注并写明依据、范围和影响。不要把估算称为原文。"
            "缺设备清单时可用已安装总投资代理，按年化成本及资本占比反推，安装与间接费用显式避免重复。"
            "回收服务可按每日处理的进料吨作为产品，排除采购和销售时对应价格填零。"
            "给出所需物耗和原始单价，按运行日填量，物量证据包含 unit，单位不带 /day。"
            "保留工厂名称顺序、已有物料键及用户给定条件，不改写地区价格。" + body.instructions
        )
    elif body.autonomous:
        msg += " 无需逐项确认，无法证明的不要填。"
    if t["mode"] == "strict":
        data["estimate"] = False
    t["completion"] = dict(batch=data, auto=body.autonomous)
    t["messages"].append({"user": True, "text": msg})
    return s.start(t, msg + " 情景预检：" + dump(summary[:12]))


@router.post("/scenario-runs/{id}/retry", status_code=202)
async def retry(id: str, s: Service = svc):
    task = s.store.get(id, "scenario")
    if task["status"] not in ("partial", "failed", "cancelled"):
        raise HTTPException(409, "No unfinished run to retry.")
    for row in task["rows"]:
        if row.get("status") != "completed":
            row.pop("error", None)
    return start_batch(
        s, task["request"], task["base"], task["rows"], {**task["metadata"], "retry_of": id}
    )


class Fill(BaseModel):
    rev: int


@router.post("/extractions/{id}/fill", status_code=202)
async def fill_project(id: str, body: Fill, s: Service = svc):
    from app.extraction.service import public
    from app.scenarios.estimates import calibrated_version, baseline, record_base_trials
    from copy import deepcopy

    t = s.read(id, body.rev)
    if not t["versions"] or t.get("question") or t.get("proposal"):
        raise HTTPException(409, "Finish the pending review first.")
    if t["mode"] == "strict":
        raise HTTPException(409, "Strict extraction requires user-supplied data.")
    old = t["versions"][-1]
    candidate = calibrated_version(t, s.store)
    if candidate:
        rows = await asyncio.to_thread(
            baseline, candidate["project"], candidate["scenario_settings"]["route_details"]
        )
        t = s.read(id, body.rev)
        if record_base_trials(candidate, rows):
            t["versions"].append(candidate)
            t.update(status="ready", progress="Project validated")
        else:
            t.update(proposal=candidate, status="review", progress="Review remaining gaps")
        t["messages"].append(dict(text=t["progress"] + " · " + candidate["title"]))
        return public(s.store.save(t))
    settings = deepcopy(
        old.get("scenario_settings") or dict(route_details={}, scenarios=[], finance={})
    )
    settings.update(indices=list(range(len(old["project"]["plants"]))), estimate=True)
    for selector in settings["scenarios"]:
        selector["retain_base"] = True
    t["completion"] = dict(batch=settings, auto=True, whole_project=True)
    msg = (
        "我选择代理值补全全部工厂。直接给出 project 动作，保留各工厂顺序、名称、已知量、物料键和用户输入。"
        "优先原文，缺项允许工程估算，每项估算 provenance.type=engineering_assumption，basis 写明计算和适用范围。"
        "每条路线都要有主产品、产量、价格、设备、投资和运行物耗。物量按运行日，consumption 及 production 的证据逐条带 unit，如 kg、t、kWh。"
        "有整厂成本时可从年化资本占比和资本回收系数推算汇总设备投资，避免重复安装和间接费。"
        "回收可建模为处理服务，投入和主产品同为处理吨数，明确排除进料采购和回收品销售时两项价格可填零。"
        "税前 LCOP 缺售价、税率可填零并注明。工资、国家地区、工艺类型、货币、利率、寿命、利用率和操作员数不得遗漏。"
        "仅按工程推算补入缺失值，不能虚构引文。实在无法确定边界时具体说明。"
    )
    t["messages"].append(dict(user=True, text=msg))
    return s.start(t, msg)
