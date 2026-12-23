"""Local paper workbench endpoints. Never accept client-supplied CLI commands or thread IDs."""
import asyncio
import shutil
import time
from typing import Literal
from fastapi import APIRouter, HTTPException, Request, UploadFile, Form, Depends
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from app.extraction import protocol
from app.extraction.service import DEFAULT, Service, public, version
from app.extraction.store import Store, uid
from app.extraction.codex import executable
from .paper import MAX_UPLOAD_BYTES, _extract_pdf_text, confirm_paper_draft, prepare_paper_draft


async def local(request: Request):
    if request.method != "GET" and request.headers.get("x-openpytea") != "paper":
        raise HTTPException(403, "Use the local paper client")
    if not hasattr(request.app.state, "papers"):
        request.app.state.papers = Service(Store())
    return request.app.state.papers


router = APIRouter()
svc = Depends(local)


class Method(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["Prompt", "Skill"]
    text: str = Field(min_length=1, max_length=60000)


class Action(BaseModel):
    rev: int
    op: Literal[
        "message",
        "accept",
        "reject",
        "edit",
        "restore",
        "retry",
        "cancel",
        "import",
        "validate",
        "generate",
    ]
    text: str = Field(default="", max_length=12000)
    ref: str = ""
    project: dict | None = None
    selected: list[int] = []


@router.get("/extractions")
async def history(s: Service = svc):
    return dict(
        tasks=[public(t) for t in s.store.list("paper")],
        methods=s.store.list("method"),
        template=DEFAULT,
        codex=bool(executable()),
    )


@router.post("/methods")
async def save_method(method: Method, s: Service = svc):
    return s.store.save(dict(id=uid(), **method.model_dump()), "method")


@router.delete("/methods/{id}")
async def delete_method(id: str, s: Service = svc):
    s.store.delete(id, "method")
    return {"ok": True}


async def prepare(file):
    name = file.filename or "paper"
    suffix = name.split(".")[-1].lower()
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if not raw or len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Upload 1 byte to 100 MB")
    if suffix == "pdf":
        text = await asyncio.to_thread(_extract_pdf_text, raw, None)
    elif suffix in ("md", "markdown", "txt", "csv"):
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise HTTPException(422, "Expected UTF-8")
    else:
        raise HTTPException(415, "Use PDF, Markdown, TXT or CSV")
    if not text.strip() or len(text) > 240000:
        raise HTTPException(422, "Expected 1–240,000 characters per file.")
    return dict(id=uid(), name=name, pdf=suffix == "pdf"), raw, text


def attach(store, t, data):
    meta, raw, text = data
    folder = store.root / t["id"]
    folder.mkdir(mode=0o700, exist_ok=True)
    (folder / meta["id"]).write_bytes(raw)
    (folder / (meta["id"] + ".txt")).write_text(text, encoding="utf8")
    t["files"].append(meta)


@router.post("/extractions", status_code=202)
async def create(
    file: UploadFile,
    instructions: str = Form("", max_length=12000),
    method: str = Form("default"),
    mode: Literal["auto", "cooperative", "strict"] = Form("cooperative"),
    s: Service = svc,
    supplements: list[UploadFile] | None = None,
):
    selected = DEFAULT if method == "default" else s.store.get(method, "method")
    data = await prepare(file)
    t = dict(
        id=uid(),
        created=int(time.time() * 1000),
        file=data[0]["name"],
        mode=mode,
        method=selected,
        instructions=instructions,
        files=[],
        versions=[],
        messages=[],
        decisions=[],
        demo=False,
        remote=True,
    )
    extra = [await prepare(f) for f in supplements or []]
    attach(s.store, t, data)
    for supplement in extra:
        attach(s.store, t, supplement)
    if instructions:
        t["messages"].append(dict(user=True, text=instructions))
    return s.start(t, "提取完整路线并生成项目。" + instructions)


@router.get("/extractions/{id}")
async def get_task(id: str, s: Service = svc):
    return public(s.store.get(id))


@router.post("/extractions/{id}/files")
async def supplement(id: str, file: UploadFile, s: Service = svc):
    data = await prepare(file)
    t = s.read(id)
    attach(s.store, t, data)
    t["messages"].append({"text": "Attached " + data[0]["name"] + ". Send a message to use it."})
    return public(s.store.save(t))


@router.get("/extractions/{id}/files/{fid}")
async def document(id: str, fid: str, s: Service = svc):
    t = s.store.get(id)
    for f in t["files"]:
        if f["id"] == fid:
            return FileResponse(
                s.store.root / id / fid,
                media_type="application/pdf" if f["pdf"] else "text/plain",
                headers={"X-Content-Type-Options": "nosniff"},
            )
    raise HTTPException(404, "Unknown file")


@router.delete("/extractions/{id}")
async def remove(id: str, s: Service = svc):
    t = s.read(id)
    s.store.delete(t["id"], "paper")
    shutil.rmtree(s.store.root / t["id"])
    return {"ok": True}


@router.get("/extractions/{id}/events")
async def events(id: str, s: Service = svc):
    s.store.get(id)

    async def stream():
        rev = -1
        while True:
            t = s.store.get(id)
            if rev != t["rev"]:
                rev = t["rev"]
                yield "data: " + protocol.dump(public(t)) + "\n\n"
            if t["status"] != "running":
                break
            await asyncio.sleep(0.6)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/extractions/{id}/actions")
async def act(id: str, body: Action, s: Service = svc):
    op = body.op
    if op == "cancel":
        t = s.store.get(id)
        if body.ref != t["job"]:
            raise HTTPException(409, "Job changed")
        return await s.cancel(t)
    t = s.read(id, body.rev)
    vs = t["versions"]
    if t.get("proposal") and op not in ("accept", "reject"):
        raise HTTPException(409, "Review this proposal first")
    if op == "generate":
        return {"text": await s.distill(t, body.text)}
    if op == "message":
        text = body.text.strip()
        if not text:
            raise HTTPException(422, "Empty message")
        if t.get("question"):
            if body.ref != t["question"]["id"]:
                raise HTTPException(409, "Question changed")
            t["decisions"].append(t["question"]["text"] + " → " + text)
            request = "用户答复：" + text + "。继续上次未完成的任务。"
        else:
            t.pop("completion", None)
            request = text
        t["messages"].append({"user": True, "text": text})
        return s.start(t, request)
    if op == "retry" and t["status"] in ("cancelled", "failed"):
        return s.start(t, t["last"])
    if op in ("accept", "reject") and t.get("proposal") and body.ref == t["proposal"]["id"]:
        v = t.pop("proposal")
        if op == "accept":
            vs.append(v)
        msg = ("Accepted" if op == "accept" else "Rejected") + " · " + v["title"]
        t["decisions"].append(msg)
        t["messages"].append({"text": msg})
        t.update(status="ready", progress=msg)
    elif op in ("edit", "restore") and vs and not t.get("question"):
        try:
            if op == "restore":
                v = next(v for v in vs if v["id"] == body.ref)
                t["proposal"] = {**v, "id": uid(), "title": "Restore " + v["title"]}
            else:
                t["proposal"] = version(
                    t,
                    body.project,
                    body.text or "Manual edit",
                    "Manual revision. Recheck the evidence against the revised inputs.",
                )
        except (ValueError, TypeError, StopIteration, KeyError) as e:
            raise HTTPException(422, str(e))
        t.update(status="review", progress="Review proposed changes")
    elif op in ("import", "validate") and vs and body.selected and not t.get("question"):
        plants = vs[-1]["project"]["plants"]
        if not all(0 <= i < len(plants) for i in body.selected):
            raise HTTPException(422, "Invalid selection")
        selected = []
        for i in dict.fromkeys(body.selected):
            sources = [r for r in vs[-1]["provenance"] if r["path"].startswith(f"/plants/{i}/")]
            selected.append(
                {**plants[i], "plant": {**plants[i]["plant"], "paper_sources": sources}}
            )
        payload = {
            "draft": {"source_document": t["file"], "summary": vs[-1]["title"], "plants": selected}
        }
        if op == "validate":
            await asyncio.to_thread(prepare_paper_draft, payload)
            return {"calculated": True, "count": len(selected)}
        return confirm_paper_draft(payload)
    else:
        raise HTTPException(409, "Action unavailable for this version")
    return public(s.store.save(t))
