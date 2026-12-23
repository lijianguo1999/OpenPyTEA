"""Run native Codex sessions for local paper projects."""
import asyncio
import json
import os
from pathlib import Path
import shutil
import signal
import sys
from uuid import uuid4

PROMPT = Path(__file__).with_name("modeling.md").read_text(encoding="utf-8")
EXTRACT = Path(__file__).with_name("parameter_extraction.md").read_text(encoding="utf-8")
ROOT = Path(__file__).resolve().parents[1]


def executable():
    return shutil.which(os.environ.get("CODEX_BIN") or "codex")


def documents(folder, files):
    """Give Codex the actual files, including image-only PDFs and large supplements."""
    return [{"file": f["name"], "path": str((folder / f["id"]).resolve(strict=True))}
            for f in files]


def prompt(task, sources, repair=None, *, extract=False, evidence=None):
    context = {"mode": task["mode"], "instructions": task["instructions"],
               "documents": sources, "messages": task["messages"],
               "runtime": {"python": sys.executable, "repository": str(ROOT),
                           "pythonpath": os.pathsep.join(map(str, (ROOT / "src", ROOT / "backend-paper")))}}
    if task["method"]["id"] != "default":
        context["extra_modeling_rules"] = task["method"]["text"]
    if task["versions"]:
        context["current_project"] = task["versions"][-1]["project"]
    if extract:
        if repair:
            context["repair"] = repair
        return EXTRACT + "\n" + json.dumps(context, ensure_ascii=False)
    if evidence is not None:
        context["economic_evidence"] = evidence
    if repair:
        context["repair"] = repair
    return PROMPT + "\n输入数据如下。若有 repair 请根据其中的实际错误修复上次输出。\n" + json.dumps(context, ensure_ascii=False)


async def generate(prompt, on_event=None, *, workspace, thread_id=None):
    """Stream JSONL notifications while sending the paper and draining stderr."""
    folder = Path(workspace).resolve()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    binary = executable()
    if not binary:
        raise RuntimeError("Codex CLI unavailable. Check CODEX_BIN.")
    output = folder / f"reply-{uuid4().hex}.json"
    # Inherit the local CLI profile, including tools and its sandbox policy.
    # Use an explicit session ID so concurrent papers never resume each other.
    args = [binary, "exec", "--json", "--cd", str(folder), "--skip-git-repo-check",
            "-o", str(output)]
    if thread_id:
        args.extend(["resume", thread_id])
    proc = await asyncio.create_subprocess_exec(
        *args, "-", cwd=folder, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, start_new_session=True, limit=8 * 1024 * 1024,
    )

    async def send():
        try:
            proc.stdin.write(prompt.encode())
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            proc.stdin.close()

    async def receive():
        errors = []
        async for line in proc.stdout:
            try:
                event = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            kind = event.get("type")
            if kind in ("error", "turn.failed"):
                errors.append(line[:1024])
            if on_event:
                on_event(event)
        return b"".join(errors)

    try:
        _, errors, stderr, code = await asyncio.gather(send(), receive(), proc.stderr.read(), proc.wait())
    finally:
        if proc.returncode is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await proc.wait()
    if code or not output.exists():
        log = (errors + stderr).lower()
        if b"401" in log or b"unauthorized" in log:
            raise RuntimeError("Codex authentication failed. Check codex login status.")
        if b"read-only file system" in log:
            raise RuntimeError("Codex cannot write its local state. Check CODEX_HOME permissions.")
        raise RuntimeError(f"Codex exec failed (exit {code}). Check CLI configuration and connectivity.")
    return output.read_text(encoding="utf-8").strip()
