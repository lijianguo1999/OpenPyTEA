"""Local Paper Analysis API. No GUI state or legacy extraction service required."""
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import re
import shutil
import time
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, APIRouter, Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

import codex_cli
import paper_assistant
import paper_scenario
import responses_api
from verify import dumps, verify
from workflow import DEFAULT, Jobs, write


@asynccontextmanager
async def lifespan(app):
    root = Path(os.getenv("OPENPYTEA_PAPER_JOBS", "~/.openpytea/paper-projects")).expanduser()
    app.state.jobs = Jobs(root)
    app.state.assistant_locks = {}
    try:
        yield
    finally:
        await app.state.jobs.close()


app = FastAPI(lifespan=lifespan)


@app.get("/api/health")
def health():
    return {"status": "ok"}


async def service(request: Request):
    if request.method != "GET" and request.headers.get("X-OpenPyTEA") != "paper":
        raise HTTPException(403, "Use the Paper Analysis client.")
    return request.app.state.jobs


router = APIRouter(prefix="/api/paper-projects")
Store = Depends(service)


def find(jobs, key):
    if key not in jobs.tasks:
        raise HTTPException(404, "Unknown paper task.")
    return jobs.tasks[key]


def methods(jobs):
    path = jobs.root / "methods.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


class Method(BaseModel):
    name: str
    kind: Literal["Prompt", "Skill"]
    text: str


@router.post("/methods")
async def add_method(method: Method, jobs=Store):
    item = dict(id=uuid4().hex, **method.model_dump())
    write(jobs.root / "methods.json", dumps([item, *methods(jobs)]))
    return item


@router.delete("/methods/{mid}")
async def remove_method(mid: str, jobs=Store):
    write(jobs.root / "methods.json", dumps([m for m in methods(jobs) if m["id"] != mid]))
    return {"ok": True}


@router.get("")
async def history(jobs=Store):
    return dict(tasks=sorted(jobs.tasks.values(), key=lambda t: -t["created"]),
                codex=bool(codex_cli.executable()), methods=methods(jobs), template=DEFAULT)


def assistant_history(jobs, key):
    path = jobs.root / key / "assistant.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def relevant_document_text(text, question, limit=9000):
    markers = re.split(r"(--- [^\n]*?page \d+ ---\n)", text)
    chunks = []
    if len(markers) > 1:
        for index in range(1, len(markers), 2):
            chunks.append(markers[index] + (markers[index + 1] if index + 1 < len(markers) else ""))
    else:
        paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
        current = ""
        for paragraph in paragraphs:
            if len(current) + len(paragraph) > 1800 and current:
                chunks.append(current)
                current = ""
            current += paragraph + "\n\n"
        if current:
            chunks.append(current)
    terms = {term.lower() for term in re.findall(r"[\w\u4e00-\u9fff]{2,}", question)}
    ranked = sorted(enumerate(chunks), key=lambda pair: (
        -sum(pair[1].lower().count(term) for term in terms), pair[0]
    ))
    selected = []
    size = 0
    for _, chunk in ranked:
        if size + len(chunk) > limit:
            continue
        selected.append(chunk)
        size += len(chunk)
        if size >= limit * 0.8:
            break
    if not selected and chunks:
        selected = [chunks[0][:limit]]
    return "\n".join(selected)


def question_terms(question):
    terms = set()
    for word in re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]{2,}", question.lower()):
        if re.fullmatch(r"[\u4e00-\u9fff]+", word):
            terms.update(word[i:i + size] for size in (2, 3, 4)
                         for i in range(max(0, len(word) - size + 1)))
        elif len(word) > 1:
            terms.add(word)
    return terms - {"论文", "项目", "当前", "请问", "哪些", "说明", "给出", "证据", "来源"}


def select_provenance(rows, question, limit=20):
    if not rows:
        return []
    is_assumption_question = bool(re.search(r"assumption|假设|估算|估值", question, re.IGNORECASE))
    is_economic_review = bool(re.search(r"audit|review|审计|复核|成本|经济|费用|资本|lcop|opex", question, re.IGNORECASE))
    if is_assumption_question:
        selected = [(index, row) for index, row in enumerate(rows)
                    if row.get("type") == "assumption"]
        if selected:
            return selected[:30]
    mandatory = []
    if is_economic_review:
        mandatory = [(index, row) for index, row in enumerate(rows)
                     if row.get("type") == "assumption"
                     or row.get("path", "").endswith("working_capital")
                     or row.get("path", "").endswith("equipment[0].purchased_cost")]
    terms = question_terms(question)
    ranked = []
    for index, row in enumerate(rows):
        text = json.dumps(row, ensure_ascii=False).lower()
        score = sum(term in text for term in terms)
        ranked.append((score, index, row))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    maximum = ranked[0][0]
    if maximum == 0:
        chosen = ranked[:min(12, limit)]
    else:
        chosen = [item for item in ranked if item[0] > 0][:limit]
    result = {index: row for index, row in mandatory}
    result.update({index: row for _, index, row in chosen})
    return list(result.items())[:40]


def compact_history(messages, turns=4, max_chars=1400):
    compact = []
    for message in messages[-turns * 2:]:
        role = message.get("role")
        text = message.get("text", "")
        if role not in ("user", "assistant") or not isinstance(text, str):
            continue
        if role == "assistant":
            text = re.sub(r"\[[a-z]\d+(?:[、,]\s*[a-z]\d+)*\]", "", text)
        compact.append(dict(role=role, text=text[:max_chars]))
    return compact


def compact_version(version):
    project = version.get("project") or {}
    routes = []
    for route in project.get("plants", []):
        plant = route.get("plant", {})
        routes.append(dict(
            name=route.get("name"), equipment=route.get("equipment"),
            plant={key: plant.get(key) for key in (
                "plant_name", "process_type", "country", "region", "currency",
                "interest_rate", "tax_rate", "plant_utilization", "project_lifetime",
                "operators_hired", "operator_hourly_rate", "plant_products",
                "variable_opex_inputs", "fixed_opex_factors", "loc_factor",
            ) if key in plant},
        ))
    validation = version.get("validation") or {}
    economics = validation.get("economics") or {}
    checks = dict(
        structure=validation.get("structure"), calculated=validation.get("calculated"),
        gaps=(validation.get("gaps") or [])[:30],
        base_trials=(validation.get("base_trials") or [])[:50],
        economics=dict(status=economics.get("status"),
                       issues=(economics.get("issues") or [])[:20],
                       coverage_gaps=(economics.get("coverage_gaps") or [])[:20]),
    )
    return dict(id=version.get("id"), title=version.get("title"),
                project=dict(metadata=project.get("project"), plants=routes),
                validation=checks, report=(version.get("report") or "")[:4000])


def assistant_context(jobs, task, question):
    folder = jobs.root / task["id"]
    sources = []
    version = task.get("versions", [])[-1] if task.get("versions") else None
    evidence = version.get("provenance", []) if version else []
    for index, row in select_provenance(evidence, question):
        compact = {key: value for key, value in row.items()
                   if key in ("path", "type", "value", "page", "quote", "basis", "url")}
        if isinstance(compact.get("quote"), str):
            compact["quote"] = compact["quote"][:350]
        if isinstance(compact.get("basis"), str):
            compact["basis"] = compact["basis"][:600]
        sources.append(dict(id=f"e{index}", kind="evidence", **compact))
    run = next((item for item in task.get("runs", []) if item["id"] == task.get("run_id")), None)
    for index, event in enumerate((run or {}).get("events", [])[-20:]):
        sources.append(dict(id=f"r{index}", kind="run_event", **event))
    documents = []
    document_budget = 36000
    for item in task.get("files", []):
        path = folder / item["id"]
        try:
            text = responses_api.document_text(path, item["name"])
        except Exception as exc:
            text = f"Text unavailable: {type(exc).__name__}: {str(exc)[:300]}"
        per_file_limit = min(24000 if not documents else 4000, document_budget)
        excerpt = relevant_document_text(text, question, per_file_limit) if per_file_limit else ""
        document_budget -= len(excerpt)
        documents.append(dict(file=item["name"], text=excerpt, excerpted=len(excerpt) < len(text)))
        sources.append(dict(id=f"d{len(documents)-1}", kind="document", file=item["name"]))
    project_context = compact_version(version) if version else None
    return dict(
        paper_project=dict(id=task["id"], file=task.get("file"), files=[f["name"] for f in task.get("files", [])]),
        run=dict(id=run.get("id"), status=run.get("status"), progress=run.get("progress"),
                 events=run.get("events", [])) if run else None,
        task_status=task.get("status"),
        production_question=task.get("question"),
        verified_project=project_context,
        documents=documents,
        sources=sources,
    )


class AssistantMessage(BaseModel):
    text: str
    language: Literal["zh-CN", "en"] = "zh-CN"


@router.get("/{key}/assistant/messages")
async def get_assistant_messages(key: str, jobs=Store):
    find(jobs, key)
    return {"messages": assistant_history(jobs, key)}


@router.post("/{key}/assistant/messages")
async def post_assistant_message(key: str, body: AssistantMessage, request: Request, jobs=Store):
    task = find(jobs, key)
    question = body.text.strip()
    if not question:
        raise HTTPException(422, "Message cannot be empty.")
    if len(question) > 8000:
        raise HTTPException(422, "Message is too long.")
    lock = request.app.state.assistant_locks.setdefault(key, asyncio.Lock())
    async with lock:
        messages = assistant_history(jobs, key)
        context = await asyncio.to_thread(assistant_context, jobs, task, question)
        try:
            result = await asyncio.to_thread(
                paper_assistant.answer, question, compact_history(messages), context, body.language,
            )
        except Exception as exc:
            raise HTTPException(502, str(exc)[:800]) from exc
        user_message = dict(id=uuid4().hex, role="user", text=question)
        citation_ids = set(result["citations"])
        citations = [source for source in context["sources"] if source["id"] in citation_ids]
        assistant_message = dict(id=uuid4().hex, role="assistant", text=result["answer"],
                                 citations=citations, run_id=task.get("run_id"),
                                 created=int(time.time() * 1000),
                                 call=dict(provider=result.get("provider"), model=result.get("model"),
                                           response_id=result.get("response_id"), usage=result.get("usage")))
        messages.extend([user_message, assistant_message])
        write(jobs.root / key / "assistant.json", dumps(messages))
        return {"messages": [user_message, assistant_message], "assistant": assistant_message,
                "usage": result.get("usage"), "model": result.get("model")}


async def upload(folder, file, main=False):
    name = Path(file.filename or "").name
    suffix = Path(name).suffix.lower()
    allowed = {".pdf", ".md", ".markdown"}
    if not main:
        allowed.update({".csv", ".txt"})
    if suffix not in allowed or not file.size or file.size > 100 * 1024**2:
        raise HTTPException(422, "Unsupported, empty or oversized file (100 MB maximum).")
    if suffix == ".pdf" and b"%PDF-" not in await file.read(1024):
        raise HTTPException(422, "Invalid PDF header.")
    await file.seek(0)
    fid = uuid4().hex + suffix
    with (folder / fid).open("wb") as out:
        await asyncio.to_thread(shutil.copyfileobj, file.file, out)
    return dict(id=fid, name=name, pdf=suffix == ".pdf")


@router.post("", status_code=202)
async def start(file: UploadFile, supplements: list[UploadFile] | None = None,
                mode: Literal["auto", "cooperative", "strict"] = Form("auto"),
                instructions: str = Form("", max_length=16000), method: str = Form("default"), jobs=Store):
    if not codex_cli.executable():
        raise HTTPException(503, "Codex CLI not found. Check CODEX_BIN.")
    rule = next((m for m in [DEFAULT, *methods(jobs)] if m["id"] == method), None)
    if not rule:
        raise HTTPException(422, "Unknown extraction method.")
    key = uuid4().hex
    folder = jobs.root / key
    folder.mkdir(mode=0o700)
    try:
        files = [await upload(folder, file, True)]
        for extra in supplements or []:
            files.append(await upload(folder, extra))
    except BaseException:
        shutil.rmtree(folder)
        raise
    return jobs.create(key, files, mode, instructions, rule)


@router.get("/{key}")
async def detail(key: str, jobs=Store):
    return find(jobs, key)


@router.get("/{key}/runs/{run_id}")
async def run_detail(key: str, run_id: str, jobs=Store):
    task = find(jobs, key)
    run = next((item for item in task.get("runs", []) if item["id"] == run_id), None)
    if not run:
        raise HTTPException(404, "Unknown paper run.")
    return run


@router.get("/{key}/events")
async def events(key: str, jobs=Store):
    task = find(jobs, key)

    async def changes():
        rev = -1
        while key in jobs.tasks:
            if rev != task["rev"]:
                rev = task["rev"]
                yield "data: " + json.dumps(task, ensure_ascii=False) + "\n\n"
            if task["status"] != "running":
                return
            await asyncio.sleep(0.4)

    return StreamingResponse(changes(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@router.get("/{key}/files/{fid}")
async def source(key: str, fid: str, jobs=Store):
    file = next((f for f in find(jobs, key)["files"] if f["id"] == fid), None)
    if not file:
        raise HTTPException(404, "Unknown file.")
    return FileResponse(jobs.root / key / fid, media_type="application/pdf" if file["pdf"] else "text/plain",
                        headers={"X-Content-Type-Options": "nosniff"})


@router.post("/{key}/files")
async def attach(key: str, file: UploadFile, jobs=Store):
    task = find(jobs, key)
    if task["status"] == "running":
        raise HTTPException(409, "Wait for the current turn.")
    item = await upload(jobs.root / key, file)
    if task["status"] == "running" or key not in jobs.tasks:
        raise HTTPException(409, "Task changed.")
    return jobs.save(task, files=[*task["files"], item])


@router.get("/{key}/project.json")
async def download(key: str, jobs=Store):
    task = find(jobs, key)
    if not task["versions"] or task.get("proposal") or task["status"] == "running" or task.get("question"):
        raise HTTPException(409, "No verified project available for export.")
    return FileResponse(jobs.root / key / task["versions"][-1]["id"] / "project.json",
                        media_type="application/json", filename="project.json")


@router.delete("/{key}")
async def delete(key: str, jobs=Store):
    task = find(jobs, key)
    if task["status"] == "running":
        raise HTTPException(409, "Cancel the running analysis before deleting.")
    if key in jobs.regional_batches:
        raise HTTPException(409, "Wait for the regional comparison to finish before deleting this paper.")
    jobs.delete(key)
    return {"ok": True}


class Action(BaseModel):
    op: str
    rev: int
    text: str = ""
    ref: str | None = None
    project: dict | None = None
    scenario: paper_scenario.Scenario | None = None
    review: dict | None = None


@router.post("/{key}/actions")
async def action(key: str, body: Action, jobs=Store):
    task = find(jobs, key)
    op = body.op
    if op == "cancel" and body.ref == task["job"]:
        return await jobs.cancel(task)
    if body.rev != task["rev"] or task["status"] == "running":
        raise HTTPException(409, "Task has changed. Please retry.")
    proposal = task.get("proposal")
    if proposal:
        if body.ref == proposal["id"] and op == "accept":
            return jobs.publish(task, proposal)
        if body.ref == proposal["id"] and op == "reject":
            return jobs.save(task, proposal=None, progress="Previous verified version retained.")
        raise HTTPException(409, "Review proposed changes first.")
    if op in ("scenario_draft", "scenario_preview", "scenario"):
        if task["status"] != "completed" or task.get("question"):
            raise HTTPException(409, "请先完成论文分析和审核。")
        try:
            if op == "scenario_draft":
                base = paper_scenario.base_version(task, body.ref)
                if not 1 <= len(body.text.strip()) <= 2000:
                    raise ValueError("请提供 1–2000 字的情景要求。")
                changes = await asyncio.to_thread(
                    paper_scenario.interpret, body.text.strip(), base, compact_version(base))
                return {"changes": changes}
            if not body.scenario:
                raise ValueError("缺少情景设置。")
            project, review = paper_scenario.preview(task, body.scenario)
            if op == "scenario_preview":
                return review
            if body.review != review:
                raise HTTPException(409, "情景内容与预览不一致，请重新预览。")
            candidate = await asyncio.to_thread(
                paper_scenario.build_version, task, body.scenario, (project, review))
        except RuntimeError as exc:
            raise HTTPException(502, str(exc)[:500]) from exc
        except (ValueError, TypeError, KeyError, ArithmeticError, IndexError, AttributeError) as exc:
            raise HTTPException(422, str(exc)[:500]) from exc
        if task["rev"] != body.rev or jobs.tasks.get(key) is not task:
            raise HTTPException(409, "版本已变化，请重新预览。")
        return jobs.publish(task, candidate)
    if op == "retry" and task["status"] in ("failed", "cancelled"):
        return jobs.start(task)
    if op == "reanalyze" and task["status"] in ("completed", "failed", "cancelled"):
        return jobs.start(task)
    if op == "answer_question" and body.text.strip():
        question = task.get("question")
        if task.get("status") != "waiting" or not question or body.ref != question.get("id"):
            raise HTTPException(409, "The production question has changed. Refresh the task.")
        task["messages"].append({"text": body.text, "user": True})
        return jobs.start(task)
    if op == "message":
        raise HTTPException(422, "Use the Paper Assistant endpoint for ordinary questions.")
    if op == "generate":
        return {"text": "\n".join(m["text"] for m in task["messages"] if m.get("user"))}
    if task["versions"] and op in ("edit", "restore", "validate"):
        previous = task["versions"][-1]
        if op == "restore":
            previous = next((v for v in task["versions"] if v["id"] == body.ref), None)
            if not previous:
                raise HTTPException(404, "Unknown version.")
        try:
            project, checks = await asyncio.to_thread(verify, body.project if op == "edit" else previous["project"])
            if op == "restore" and previous["validation"].get("base_trials") == checks["base_trials"]:
                checks = previous["validation"]
        except Exception as exc:
            raise HTTPException(422, f"OpenPyTEA validation failed: {exc}") from exc
        if body.rev != task["rev"] or key not in jobs.tasks:
            raise HTTPException(409, "Task changed during validation.")
        if op == "validate":
            return checks
        candidate = dict(previous, id=uuid4().hex, title=body.text or "Restored version",
                         project=project, validation=checks)
        if op == "edit":
            candidate.update(provenance=[], report="Manual revision. See earlier version for original evidence.")
        return jobs.save(task, proposal=candidate, progress="Verified · Review changes")
    raise HTTPException(422, "Unsupported operation for current task.")


app.include_router(router)
