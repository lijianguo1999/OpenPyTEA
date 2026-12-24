"""Resolve a frozen project version, then run independently of GUI state."""
import asyncio
from copy import deepcopy
import time
from fastapi import HTTPException
from openpytea.io import __version__
from app.extraction.store import uid
from .catalog import catalog
from .engine import resolve, execute, artifacts
from .estimates import estimate_paper, supplement_units


def prepare(request, store):
    request = deepcopy(request)
    base = request.get("project")
    notes = {}
    metadata = {"engine": __version__, "source": "uploaded project"}
    if request.get("paper_id") and base is not None:
        raise HTTPException(422, "Choose either an accepted version or a standalone project.")
    if request.get("paper_id"):
        task = store.get(request["paper_id"])
        version = next((v for v in task["versions"] if v["id"] == request["version_id"]), None)
        if not version:
            raise HTTPException(409, "Reopen the paper and choose an accepted version.")
        base = version["project"]
        metadata.update(
            source=task["file"],
            version=version["id"],
            provenance=version["provenance"],
            report=version["report"],
        )
    if not isinstance(base, dict) or not isinstance(base.get("plants"), list) or not base["plants"]:
        raise HTTPException(422, "Supply a standard project.json with plants.")
    indices = request["indices"]
    if len(set(indices)) != len(indices) or any(not 0 <= i < len(base["plants"]) for i in indices):
        raise HTTPException(422, "Invalid plant selection.")
    if not isinstance(base.get("project"), dict) or not isinstance(
        base["project"].get("name"), str
    ):
        raise HTTPException(422, "Missing project name.")
    names = []
    for index in indices:
        entry = base["plants"][index]
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("plant"), dict)
            or not isinstance(entry.get("name"), str)
            or not entry.get("name")
            or entry["name"] != entry["plant"].get("plant_name")
            or entry["name"] in names
        ):
            raise HTTPException(422, "Require unique, matching route and plant names.")
        names.append(entry["name"])
    if not isinstance(base.get("analysis", {}), dict):
        raise HTTPException(422, "Invalid analysis configuration.")
    if request.get("paper_id"):
        if task.get("mode") == "strict":
            request["estimate"] = False
        supplement_units(request["route_details"], base, version["provenance"])
        base, notes = estimate_paper(request, task, store, base)
        if notes:
            metadata["engineering_estimates"] = notes
        elif version.get("estimated"):
            metadata["estimated"] = True
    scenarios, prices = catalog()
    options = []
    for selector in request["scenarios"]:
        sid = selector["id"]
        if sid == "custom":
            if not selector.get("region") or not selector.get("year"):
                raise HTTPException(422, "Enter a custom scenario name and year.")
            scenario = dict(
                id=uid(), library="Custom", region=selector["region"], year=selector["year"]
            )
        else:
            if sid not in scenarios:
                raise HTTPException(422, f"Unknown scenario: {sid}")
            scenario = scenarios[sid]
        if notes:
            selector["retain_base"] = True
        if notes and sid.startswith("CN:"):
            if "CNY" not in selector["fx"]:
                selector["fx"]["CNY"] = 1 / 7.2
                selector["fx_note"] = "Assumed 7.20 CNY/USD"
            selector["proxies"].setdefault(
                "硫酸", "Estimated sulfuric acid proxy. Grade and price quality unverified."
            )
        options.append({**selector, "scenario": scenario, "prices": prices.get(sid, [])})
    if len({o["scenario"]["id"] for o in options}) != len(options):
        raise HTTPException(422, "Duplicate scenario")
    try:
        rows = resolve(base, indices, options, request["route_details"], request["finance"])
    except (KeyError, ValueError, TypeError, AttributeError, IndexError) as exc:
        raise HTTPException(422, f"Invalid project or scenario: {exc}") from exc
    for row in rows:
        if metadata.get("estimated"):
            row["estimated"] = True
            row["notes"].append("基础项目含代理值，请核对论文版本的假设记录。")
        if row["index"] in notes:
            row["estimated"] = True
            row["notes"].extend(notes[row["index"]])
            if row["scenario"]["library"] == "CN":
                row["notes"].append("无人民币汇率时按 7.2 CNY/USD 估算，地区硫酸价格为规格未经核实的代理价。")

        if request.get("estimate"):
            for d in row["decisions"]:
                if d.get("source") == "retained_base":
                    row["notes"].append(
                        f'{d["field"]} 无匹配报价，沿用基础单价 {d["final"]} {d["target_unit"]}。'
                    )
    return base, rows, metadata


def preview(task):
    result = {k: v for k, v in task.items() if k not in ("metadata", "base", "request", "rows", "summary")} | {
        "rows": [{k: v for k, v in r.items() if k != "entry"} for r in task["rows"]]
    }
    if task.get("summary") is not None:
        result["summary"] = task["summary"]
    return result


async def run_batch(task, service):
    try:
        completed = sum(row.get("status") == "completed" for row in task["rows"])
        groups = {}
        for index, row in enumerate(task["rows"]):
            groups.setdefault(row["scenario"]["id"], []).append((index, row))
        for group in groups.values():
            pending = [(i, row) for i, row in group if row.get("status") != "completed"]
            if not pending:
                continue
            result = await asyncio.to_thread(
                execute, task["base"], [deepcopy(row) for _, row in pending]
            )
            for (index, _), row_result in zip(pending, result):
                task["rows"][index] = row_result
            completed += len(pending)
            task["progress"] = f'{completed} / {len(task["rows"])}'
            if completed % 10 == 0 or completed == len(task["rows"]):
                service.store.save(task, "scenario")
        task["status"] = (
            "completed" if all(r["status"] == "completed" for r in task["rows"]) else "partial"
        )
    except asyncio.CancelledError:
        task["status"] = "cancelled"
        raise
    except Exception as e:
        task.update(status="failed", progress=str(e)[:300])
    finally:
        service.store.save(task, "scenario")


def start_batch(service, request, base, rows, metadata):
    task = dict(
        id=uid(),
        created=int(time.time() * 1000),
        status="running",
        progress="Starting OpenPyTEA",
        base=base,
        rows=rows,
        request=request,
        metadata=metadata,
    )
    service.store.save(task, "scenario")
    job = asyncio.create_task(run_batch(task, service))
    service.jobs[task["id"]] = job
    job.add_done_callback(lambda done: service.jobs.pop(task["id"], None))
    return preview(task)


def export(task):
    if task["status"] == "running":
        raise HTTPException(409, "Run is still in progress.")
    return artifacts(task["base"], task["rows"], {**task["metadata"], "settings": task["request"]})
