"""LLM-assisted extraction of TEA inputs from research papers."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import ValidationError
from pypdf import PdfReader

from app import project_store, state
from app.plant_factory import build_equipment_list
from app.schemas import PlantConfigIn
from openpytea.plant import Plant

router = APIRouter()
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
MAX_PAPER_CHARS = 120_000


def _load_local_env() -> None:
    """Read simple KEY=value lines from the workspace .env without logging them."""
    configured = os.getenv("OPENPYTEA_ENV_FILE")
    env_path = Path(configured).expanduser() if configured else Path(__file__).resolve().parents[3] / ".env"
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip("\"'")
        if key and key not in os.environ:
            os.environ[key] = value


def _extract_pdf_text(data: bytes, limit: int | None = MAX_PAPER_CHARS) -> str:
    try:
        reader = PdfReader(__import__("io").BytesIO(data))
        pages = []
        for number, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            if text.strip():
                pages.append(f"[PAGE {number}]\n{text}")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not read PDF: {exc}") from exc
    if not pages:
        raise HTTPException(
            status_code=422,
            detail="No selectable text found. Scanned PDFs need OCR before import.",
        )
    return "\n\n".join(pages)[:limit]


def _stream_chat_completion(base_url: str, model: str, api_key: str,
                            prompt: str, timeout: int, max_tokens: int) -> str:
    payload = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "stream": True,
    }).encode("utf-8")
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "Accept": "text/event-stream",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            chunks: list[str] = []
            raw_lines: list[str] = []
            for raw in response:
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                raw_lines.append(line)
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    event = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if not isinstance(event, dict):
                    continue
                # Some OpenAI-compatible gateways emit usage/terminal events
                # with an empty choices array. Those events carry no text.
                choices = event.get("choices")
                if not isinstance(choices, list) or not choices:
                    continue
                first_choice = choices[0]
                if not isinstance(first_choice, dict):
                    continue
                delta = first_choice.get("delta") or {}
                if not isinstance(delta, dict):
                    continue
                content = delta.get("content")
                if isinstance(content, str):
                    chunks.append(content)
                elif isinstance(content, list):
                    chunks.extend(part.get("text", "") for part in content
                                  if isinstance(part, dict))
            result = "".join(chunks)
            if result:
                return result
            # Some compatible gateways ignore stream=true and return JSON.
            body = "\n".join(raw_lines)
            try:
                parsed = json.loads(body)
                return parsed["choices"][0]["message"]["content"]
            except (json.JSONDecodeError, KeyError, IndexError, TypeError):
                raise HTTPException(status_code=502, detail="LLM returned an empty or unreadable response")
    except urllib.error.HTTPError as exc:
        detail = exc.read(2000).decode("utf-8", errors="replace")
        raise HTTPException(status_code=502, detail=f"LLM API error ({exc.code}): {detail}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise HTTPException(status_code=502, detail=f"Could not reach the configured LLM API: {exc}") from exc


def _json_from_model(content: str) -> dict:
    content = content.strip()
    content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.I)
    try:
        result = json.loads(content)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=502, detail=f"LLM response was not valid JSON: {exc}") from exc
    if not isinstance(result, dict) or not isinstance(result.get("plants"), list):
        raise HTTPException(status_code=502, detail="LLM response must contain a plants array")
    return result


@router.post("/extract")
async def extract_paper(file: UploadFile = File(...)):
    """Extract a reviewable, source-annotated TEA draft from a text PDF."""
    if file.content_type != "application/pdf" and not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(status_code=415, detail="Upload a PDF paper")
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="PDF exceeds 100 MB")
    paper_text = _extract_pdf_text(data)

    _load_local_env()
    api_key = os.getenv("AICODEMIRROR_API_KEY", "").strip()
    if not api_key or api_key == "replace_with_your_api_key":
        raise HTTPException(
            status_code=503,
            detail="Set AICODEMIRROR_API_KEY in the workspace .env file, then restart the backend.",
        )
    base_url = os.getenv("AICODEMIRROR_BASE_URL", "https://api.aicodemirror.net/v1").strip()
    model = os.getenv("AICODEMIRROR_MODEL", "gpt-6-astra").strip()
    timeout = int(os.getenv("AICODEMIRROR_TIMEOUT_SECONDS", "180"))
    max_tokens = int(os.getenv("AICODEMIRROR_MAX_TOKENS", "12000"))
    prompt = f"""Extract candidate techno-economic assessment inputs from the research paper below.
Return JSON only, using this shape:
{{"project_name":"...","summary":"...","plants":[{{"name":"route/scenario name","plant":{{"plant_name":"...","process_type":"Fluids|Solids|Mixed|Electrical","currency":"...","interest_rate":null,"project_lifetime":null,"plant_utilization":null,"plant_products":{{}},"variable_opex_inputs":{{}},"paper_sources":[{{"field":"...","page":1,"location":"table/section","quote":"short evidence"}}]}},"equipment":[{{"name":"...","param":null,"process_type":"Fluids|Solids|Mixed|Electrical","category":null,"type":null,"material":null,"num_units":1,"purchased_cost":null,"cost_year":null,"source_evidence":{{"page":1,"location":"...","quote":"..."}}}}],"missing_inputs":["..."]}}]}}
Rules: do not invent values or infer costs without evidence; use null for unknown numeric/equipment fields and record them in missing_inputs. Preserve source units and currencies in source_evidence or plant.paper_sources. Distinguish equipment purchase cost from installed/fixed capital. If several process routes or scenarios are evaluated, return one plant entry per route/scenario. For equipment, use an OpenPyTEA cost-database category/type only if the paper's equipment and sizing basis clearly support that match; otherwise leave category/type null and preserve any paper-reported purchased_cost. plant_products keys should be product names and values may contain production and price; variable_opex_inputs keys should name feed/utilities and values may contain consumption and price. Do not write markdown fences.

PAPER TEXT (page markers are included):
{paper_text}
"""
    content = _stream_chat_completion(base_url, model, api_key, prompt, timeout, max_tokens)
    draft = _json_from_model(content)
    draft["source_document"] = file.filename or "uploaded-paper.pdf"
    return {"draft": draft, "model": model, "notice": "Paper text was sent to the configured LLM API for extraction. Review every field before adding plants."}


def prepare_paper_draft(data: dict):
    """Build and calculate all routes without writing to the open project."""
    draft = data.get("draft")
    if not isinstance(draft, dict) or not isinstance(draft.get("plants"), list) or not draft["plants"]:
        raise HTTPException(status_code=400, detail="Draft must contain at least one plant")
    if len(draft["plants"]) > 50:
        raise HTTPException(status_code=400, detail="A paper import may contain at most 50 routes")

    prepared = []
    for i, route in enumerate(draft["plants"], start=1):
        if not isinstance(route, dict) or not isinstance(route.get("plant"), dict):
            raise HTTPException(status_code=400, detail=f"Route {i} must contain a plant configuration")
        raw_equipment = route.get("equipment")
        if not isinstance(raw_equipment, list) or not raw_equipment:
            raise HTTPException(status_code=400, detail=f"Route {i} needs at least one equipment item")
        equipment_specs = []
        for j, item in enumerate(raw_equipment, start=1):
            if not isinstance(item, dict):
                raise HTTPException(status_code=400, detail=f"Route {i}, equipment {j} is invalid")
            spec = {k: v for k, v in item.items() if k in {
                "name", "param", "process_type", "category", "type", "material",
                "num_units", "purchased_cost", "cost_year", "target_year", "cost_func",
                "components", "installation", "erection_factor", "piping_factor",
                "instrumentation_factor", "electrical_factor", "civil_factor",
                "structural_factor", "lagging_factor", "material_factor",
            } and v is not None}
            if not spec.get("param") and not spec.get("purchased_cost") and not spec.get("components"):
                raise HTTPException(status_code=400, detail=f"Route {i}, equipment {j} needs a size parameter or purchased cost")
            equipment_specs.append(spec)
        try:
            built = build_equipment_list(equipment_specs)
            config = PlantConfigIn(**route["plant"]).model_dump()
            config["plant_name"] = route.get("name") or config.get("plant_name") or f"Paper route {i}"
            config["paper_sources"] = {
                "document": draft.get("source_document"),
                "project_summary": draft.get("summary", ""),
                "plant_sources": route["plant"].get("paper_sources", []),
                "equipment_sources": [item.get("source_evidence") for item in raw_equipment if item.get("source_evidence")],
            }
            candidate = Plant({**config, "equipment": built})
            candidate.calculate_all()
        except (ValidationError, KeyError, ValueError, TypeError, ArithmeticError, IndexError, AttributeError) as exc:
            raise HTTPException(status_code=400, detail=f"Route {i} is not runnable: {exc}") from exc
        prepared.append((equipment_specs, config))

    return prepared


@router.post("/confirm")
def confirm_paper_draft(data: dict):
    """Validate a reviewed draft and add its routes to the open project."""
    prepared = prepare_paper_draft(data)
    project_store.ensure_project()
    for equipment, config in prepared:
        project_store.add_plant(config["plant_name"], equipment, config)
    return {**project_store.overview(), "results": state.results or None}
