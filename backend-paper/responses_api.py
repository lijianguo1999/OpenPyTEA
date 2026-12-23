"""Extract paper evidence through the configured Responses API."""
import json
import os
from pathlib import Path
import shlex
import urllib.error
import urllib.request

from pypdf import PdfReader

from codex_cli import ROOT

EXTRACT = Path(__file__).with_name("parameter_extraction.md").read_text(encoding="utf-8")


def settings():
    values = dict(os.environ)
    env_file = ROOT / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            name, separator, value = line.partition("=")
            if separator and name.strip() not in values:
                parts = shlex.split(value, comments=True)
                values[name.strip()] = parts[0] if len(parts) == 1 else value.strip().strip("\"'")
    key = values.get("AICODEMIRROR_API_KEY")
    if not key:
        raise RuntimeError("Responses API key is missing. Set AICODEMIRROR_API_KEY or configure it in the repository .env.")
    base = values.get("AICODEMIRROR_BASE_URL", "https://api.aicodemirror.net/v1").rstrip("/")
    return dict(
        key=key,
        url=base if base.endswith("/responses") else base + "/responses",
        model=values.get("AICODEMIRROR_MODEL", "gpt-6-astra"),
        timeout=max(float(values.get("AICODEMIRROR_TIMEOUT_SECONDS", "300")), 600),
        max_output_tokens=int(values.get("AICODEMIRROR_MAX_TOKENS", "12000")),
        effort=values.get("AICODEMIRROR_REASONING_EFFORT", "high"),
    )


def document_text(path: Path, name: str) -> str:
    markdown = path.with_suffix(".md")
    if not markdown.is_file():
        mirrors = list((ROOT / "论文").rglob(Path(name).stem + ".md"))
        if len(mirrors) == 1:
            markdown = mirrors[0]
    if path.suffix.lower() == ".pdf" and markdown.is_file() and markdown.stat().st_size:
        return f"Source: text extraction of {name}; page markers are retained where available.\n" + markdown.read_text(encoding="utf-8-sig")
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        reader = PdfReader(str(path))
        pages = []
        for index, page in enumerate(reader.pages, 1):
            text = page.extract_text() or ""
            if text.strip():
                pages.append(f"\n--- {name}, page {index} ---\n{text}")
        result = "".join(pages)
        if not result.strip():
            raise ValueError(f"No selectable text found in {name}. OCR the scanned PDF before API evidence extraction.")
        return result
    return path.read_text(encoding="utf-8-sig")


def response_text(payload):
    if payload.get("status", "completed") != "completed":
        raise RuntimeError(f"Responses API returned an incomplete response: {payload.get('incomplete_details')}")
    parts = [part.get("text", "") for item in payload.get("output", [])
             if item.get("type") == "message"
             for part in item.get("content", []) if part.get("type") == "output_text"]
    text = "\n".join(part for part in parts if part.strip())
    if not text:
        raise RuntimeError("Responses API returned no output text.")
    return text


def extract_evidence(folder: Path, files: list[dict], task: dict, repair=None):
    """Send paper text to the API and return its evidence JSON plus safe call metadata."""
    cfg = settings()
    docs = [dict(file=item["name"], text=document_text(folder / item["id"], item["name"])) for item in files]
    context = dict(mode=task["mode"], instructions=task["instructions"], documents=docs)
    if repair:
        context["repair"] = repair
    prompt = EXTRACT + "\n" + json.dumps(context, ensure_ascii=False)
    body = dict(model=cfg["model"], input=prompt, reasoning={"effort": cfg["effort"]},
                max_output_tokens=cfg["max_output_tokens"], stream=False)
    request = urllib.request.Request(
        cfg["url"], data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {cfg['key']}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=cfg["timeout"]) as response:
            payload = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"Responses API HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"Responses API connection failed: {exc}") from exc
    return response_text(payload), dict(
        provider="responses_api", model=payload.get("model", cfg["model"]),
        response_id=payload.get("id"), status=payload.get("status", "completed"),
        usage=payload.get("usage"), input_files=[item["name"] for item in files],
    )
