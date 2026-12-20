"""Single-process paper jobs. Only fully calculated versions can become current."""
import asyncio
import json
import shutil
import time
from uuid import uuid4

import codex_cli
import responses_api
from economics import validate_evidence
from verify import decode, dumps, version

DEFAULT = dict(id="default", name="OpenPyTEA default", kind="Prompt", text=codex_cli.PROMPT)


def write(path, text):
    temp = path.with_suffix(".tmp")
    temp.write_text(text, encoding="utf-8")
    temp.replace(path)


def review_label(candidate):
    state = candidate["validation"].get("economics", {}).get("status")
    if state == "needs_review":
        return "Economic review required"
    if state == "matched_reported_metrics":
        return "Reported metrics matched"
    return "Calculated"


class Jobs:
    def __init__(self, root):
        self.root = root
        root.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.tasks = {}
        self.workers = {}
        self.regional_batches = set()
        self.capacity = asyncio.Semaphore(2)
        for path in root.glob("*/task.json"):
            task = json.loads(path.read_text(encoding="utf-8"))
            self.tasks[task["id"]] = task
            if task["status"] == "running":
                self.save(task, status="failed", progress="Service restarted. Retry the analysis.")

    def save(self, task, *, update_run=True, **changes):
        before_status = task.get("status")
        before_progress = task.get("progress")
        task.update(changes)
        run = next((item for item in task.get("runs", []) if item["id"] == task.get("run_id")), None) if update_run else None
        if run:
            now = int(time.time() * 1000)
            status = task.get("status")
            progress = task.get("progress")
            if status != before_status or progress != before_progress:
                run.setdefault("events", []).append(dict(
                    at=now,
                    status=status,
                    progress=progress,
                ))
            run["status"] = status
            run["progress"] = progress
            run["updated"] = now
            if status in ("completed", "failed", "cancelled", "waiting"):
                run["finished"] = now
        task["rev"] += 1
        write(self.root / task["id"] / "task.json", dumps(task))
        if run:
            folder = self.root / task["id"] / "runs" / run["id"]
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            write(folder / "run.json", dumps(run))
        return task

    def create(self, key, files, mode, instructions, method):
        task = dict(id=key, rev=0, remote=True, created=int(time.time()*1000), demo=False,
                    files=files, file=files[0]["name"], mode=mode, method=method,
                    instructions=instructions, versions=[], messages=[])
        self.tasks[key] = task
        return self.start(task)

    def start(self, task):
        now = int(time.time() * 1000)
        run = dict(id=uuid4().hex, created=now, updated=now, status="running",
                   trigger=("retry" if task.get("status") in ("failed", "cancelled") else
                            "continue" if task.get("status") == "waiting" else
                            "reanalyze" if task.get("status") == "completed" else "start"),
                   input_files=[file["id"] for file in task["files"]],
                   input_manifest=[dict(id=file["id"], name=file["name"]) for file in task["files"]],
                   config=dict(mode=task["mode"], method=task["method"], instructions=task["instructions"]),
                   events=[])
        task.setdefault("runs", []).append(run)
        task["run_id"] = run["id"]
        self.save(task, status="running", job=uuid4().hex, progress="Reading uploaded documents…", question=None)
        self.workers[task["id"]] = asyncio.create_task(self.run(task))
        return task

    def publish(self, task, candidate):
        folder = self.root / task["id"] / candidate["id"]
        folder.mkdir(exist_ok=True)
        for field in ("project", "provenance", "validation"):
            write(folder / (field + ".json"), dumps(candidate[field]))
        write(folder / "report.md", candidate["report"])
        if "economics" in candidate["validation"]:
            write(folder / "comparison.json", dumps(candidate["validation"]["economics"]))
        if candidate.get("economic_evidence"):
            write(folder / "parameters.json", dumps(candidate["economic_evidence"]))
        task["versions"].append(candidate)
        label = review_label(candidate)
        return self.save(task, update_run="scenario" not in candidate["validation"],
                         proposal=None, status="completed", progress=f"{label} · OpenPyTEA passed")

    async def run(self, task):
        key = task["id"]
        try:
            async with self.capacity:
                sources = await asyncio.to_thread(codex_cli.documents, self.root / key, task["files"])
                workspace = self.root / key / "workspace"

                def progress(event):
                    if event.get("type") == "thread.started" and event.get("thread_id"):
                        self.save(task, thread_id=event["thread_id"])

                async def generate(**kwargs):
                    return await codex_cli.generate(
                        codex_cli.prompt(task, sources, **kwargs), progress,
                        workspace=workspace, thread_id=task.get("thread_id"),
                    )

                evidence = task.get("economic_evidence")
                manifest = [f["id"] for f in task["files"]]
                if not evidence or manifest != task.get("evidence_files"):
                    repair = None
                    extraction_attempts = []
                    for attempt in range(3):
                        self.save(task, progress=f"Extracting paper evidence with Responses API · {attempt + 1}/3")
                        raw, api_call = await asyncio.to_thread(
                            responses_api.extract_evidence, self.root / key, task["files"], task, repair,
                        )
                        extraction_attempts.append(api_call)
                        task["evidence_attempts"] = extraction_attempts
                        self.save(task)
                        try:
                            evidence = validate_evidence(decode(raw))
                            break
                        except (ValueError, KeyError, TypeError) as exc:
                            extraction_attempts[-1]["validation_error"] = str(exc)[:600]
                            self.save(task)
                            if attempt == 2:
                                raise ValueError(f"Paper evidence extraction failed: {exc}") from exc
                            repair = {"error": str(exc)[:600], "previous_response": raw[:100000]}
                    self.save(task, economic_evidence=evidence, evidence_files=manifest)
                    write(self.root / key / "parameters.json", dumps(evidence))
                    task["evidence_call"] = api_call
                    self.save(task)

                baseline = task["versions"][-1]["project"] if task["versions"] else None
                original = next((v.get("economic_baseline") or v["project"]
                                 for v in reversed(task["versions"])
                                 if v.get("economic_evidence") == evidence
                                 and v.get("evidence_files") == manifest), None)
                repair, best, best_rank = None, None, None
                for attempt in range(4):
                    self.save(task, progress=(f"Codex is repairing the project · {attempt}/3" if attempt
                                              else "Codex is building the project from paper evidence…"))
                    raw = await generate(evidence=evidence, repair=repair)
                    self.save(task, progress="Running OpenPyTEA for all routes…")
                    try:
                        data = decode(raw)
                        if data.get("question"):
                            question = str(data["question"])
                            options = [str(x) for x in (data.get("options") or [])]
                            task["messages"].append({"text": question})
                            self.save(task, status="waiting", progress="More information needed",
                                      question=dict(id=uuid4().hex, text=question, options=options))
                            return
                        self.save(task, progress="Converting inputs locally with Pint and verifying OpenPyTEA…")
                        candidate = await asyncio.to_thread(
                            version, data, task["mode"], "Codex · OpenPyTEA", evidence,
                            baseline, original,
                        )
                        candidate["evidence_files"] = manifest
                        economics = candidate["validation"]["economics"]
                        issues = economics["issues"]
                        rank = (len(issues), sum(abs(row.get("relative_error") or 0) for row in issues))
                        if best_rank is None or rank < best_rank:
                            best, best_rank = candidate, rank
                        if not issues:
                            break
                        repair = {"economics": economics, "previous_response": raw[:100000]}
                        self.save(task, progress=f"Detected {len(issues)} economic discrepancies")
                        task["messages"].append({"text": f"Validation · {len(issues)} economic discrepancies"})

                    except Exception as exc:
                        error = f"{type(exc).__name__}: {str(exc)[:600]}"
                        if attempt == 3 and best is None:
                            raise ValueError("Project validation failed. " + error) from exc
                        repair = {"error": error, "previous_response": raw[:100000]}
                        task["messages"].append({"text": "Validation · " + error})
                candidate = best
                count = len(candidate["project"]["plants"])
                task["messages"].append({"text": f"OpenPyTEA calculated {count} route(s). " +
                                        ("Review engineering assumptions in Missing inputs." if candidate["estimated"]
                                         else "Review the parameter sources in Evidence.")})
                if task["versions"]:
                    self.save(task, proposal=candidate, status="completed", progress=f"{review_label(candidate)} · Review changes")
                else:
                    self.publish(task, candidate)
        except asyncio.CancelledError:
            self.save(task, status="cancelled", progress="Analysis cancelled")
            raise
        except Exception as exc:
            error = str(exc)[:800]
            self.save(task, status="failed", progress=error or type(exc).__name__)
        finally:
            self.workers.pop(key, None)

    async def cancel(self, task):
        worker = self.workers.get(task["id"])
        if worker:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
            if task["status"] == "running":
                self.workers.pop(task["id"], None)
                self.save(task, status="cancelled", progress="Analysis cancelled")
        return task

    async def close(self):
        for key in list(self.workers):
            await self.cancel(self.tasks[key])

    def delete(self, key):
        shutil.rmtree(self.root / key)
        del self.tasks[key]
