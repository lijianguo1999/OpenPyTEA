"""Deterministic and optional model-assisted summaries for LCOP runs."""
from __future__ import annotations

import json
import math
from statistics import median
from typing import Any


def _money(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and math.isfinite(value) else None


def deterministic_summary(task: dict, language: str = "zh-CN") -> dict:
    en = language == "en"
    rows = task.get("rows", [])
    completed = [r for r in rows if r.get("status") == "completed" and r.get("result")]
    values = [_money(r["result"].get("lcop")) for r in completed]
    values = [v for v in values if v is not None]
    findings: list[dict] = []
    anomalies: list[dict] = []
    cautions: list[str] = []
    if completed and values:
        ordered = sorted(completed, key=lambda r: r["result"]["lcop"])
        low, high = ordered[0], ordered[-1]
        low_id, high_id = f"row:{rows.index(low)}", f"row:{rows.index(high)}"
        findings.append({
            "kind": "ranking",
            "text": (
                f"{low['route']} has the lowest LCOP in {low['scenario']['region']} at {low['result']['lcop']:.5g} {low.get('unit', '')}."
                if en else f"{low['route']} 在 {low['scenario']['region']} 的 LCOP 最低，为 {low['result']['lcop']:.5g} {low.get('unit', '')}。"
            ),
            "evidence": [low_id],
        })
        if high is not low:
            findings.append({
                "kind": "ranking",
                "text": (
                    f"{high['route']} has the highest LCOP in {high['scenario']['region']} at {high['result']['lcop']:.5g} {high.get('unit', '')}."
                    if en else f"{high['route']} 在 {high['scenario']['region']} 的 LCOP 最高，为 {high['result']['lcop']:.5g} {high.get('unit', '')}。"
                ),
                "evidence": [high_id],
            })
        mid = median(values)
        if mid and max(values) / mid >= 1.5:
            outliers = [r for r in completed if r["result"]["lcop"] >= 1.5 * mid]
            for row in outliers:
                anomalies.append({
                    "kind": "outlier",
                    "text": (
                        f"The LCOP for {row['route']} / {row['scenario']['region']} is more than 1.5 times the median of completed results. Review the cost breakdown and regional prices."
                        if en else f"{row['route']} / {row['scenario']['region']} 的 LCOP 高于完成结果中位数的 1.5 倍，建议核对成本构成和区域价格。"
                    ),
                    "evidence": [f"row:{rows.index(row)}"],
                })
        labels = (("capital cost", "fixed OPEX", "variable OPEX") if en else ("资本成本", "固定 OPEX", "可变 OPEX"))
        for (metric, _), label in zip((("capex", ""), ("fixed_opex", ""), ("variable_opex", "")), labels):
            metric_rows = [r for r in completed if _money(r.get("result", {}).get(metric)) is not None]
            if metric_rows:
                top = max(metric_rows, key=lambda r: r["result"][metric])
                findings.append({
                    "kind": "cost_driver",
                    "text": (
                        f"The highest {label} is for {top['route']} / {top['scenario']['region']}."
                        if en else f"{label}最高的是 {top['route']} / {top['scenario']['region']}。"
                    ),
                    "evidence": [f"row:{rows.index(top)}"],
                })
    failed = [r for r in rows if r.get("status") != "completed"]
    if failed:
        cautions.append(f"{len(failed)} route–scenario combinations did not complete. Findings cover completed results only." if en else f"{len(failed)} 个路线–情景组合未完成，结论只覆盖已完成结果。")
    estimated = [r for r in completed if r.get("estimated")]
    if estimated:
        cautions.append(f"{len(estimated)} completed results include engineering estimates or proxy values." if en else f"{len(estimated)} 个完成结果包含工程估算或代理值。")
    reviewed = [r for r in completed if r.get("reference_review")]
    if reviewed:
        cautions.append(f"{len(reviewed)} results differ from paper reference values. Review the recorded reference checks." if en else f"{len(reviewed)} 个结果存在原文参考值差异，建议结合参考值核对记录复核。")
    if not completed:
        cautions.append("There are no completed results to summarize." if en else "当前没有可用于总结的完成结果。")
    return {
        "headline": (f"Completed {len(completed)} of {len(rows)} LCOP combinations." if en else f"已完成 {len(completed)} / {len(rows)} 个 LCOP 组合。"),
        "key_findings": findings[:8],
        "anomalies": anomalies[:8],
        "cautions": cautions,
        "deterministic": True,
    }


def _model_summary(base: dict, language: str) -> dict | None:
    try:
        from paper_assistant import request_text
    except ImportError:
        return None
    prompt = """You summarize a completed OpenPyTEA LCOP run. Use only the supplied JSON.
Do not recalculate values, change statuses, or claim unsupported causes. Mark causes as possible
causes when they are hypotheses. Return only JSON with keys headline, key_findings, anomalies,
cautions. key_findings and anomalies are arrays of objects with kind, text, and evidence.
Keep evidence IDs such as row:3 exactly as supplied. Write in the requested language.
""" + json.dumps({"language": language, "run": base}, ensure_ascii=False)
    try:
        # Result-page summaries should return promptly. A slow model request
        # must not keep the completed LCOP result hidden while the UI waits.
        raw, payload, model = request_text(prompt, timeout=20)
        text = raw.strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        data = json.loads(text)
        if not isinstance(data, dict) or not isinstance(data.get("headline"), str):
            return None
        allowed = {item["id"] for item in base.get("rows", [])}
        for key in ("key_findings", "anomalies"):
            items = data.get(key, [])
            if not isinstance(items, list):
                data[key] = []
                continue
            clean = []
            for item in items[:8]:
                if not isinstance(item, dict) or not isinstance(item.get("text"), str):
                    continue
                item["evidence"] = [x for x in item.get("evidence", []) if isinstance(x, str) and x in allowed]
                clean.append(item)
            data[key] = clean
        if not isinstance(data.get("cautions", []), list):
            data["cautions"] = []
        data["model"] = model
        data["response_id"] = payload.get("id")
        data["deterministic"] = False
        return data
    except Exception:
        return None


def generate_summary(task: dict, language: str = "zh-CN") -> dict:
    deterministic = deterministic_summary(task, language)
    compact = {
        "status": task.get("status"),
        "rows": [
            {
                "id": f"row:{i}",
                "route": row.get("route"),
                "region": (row.get("scenario") or {}).get("region"),
                "year": (row.get("scenario") or {}).get("year"),
                "status": row.get("status"),
                "unit": row.get("unit"),
                "product": row.get("product"),
                "result": row.get("result"),
                "estimated": row.get("estimated", False),
                "reference_review": row.get("reference_review", False),
                "coverage": row.get("coverage"),
                "gaps": row.get("gaps", []),
            }
            for i, row in enumerate(task.get("rows", []))
        ],
        "deterministic": deterministic,
    }
    model = _model_summary(compact, language)
    result = model or deterministic
    result["model_status"] = "completed" if model else "unavailable"
    if not model:
        result["model_note"] = (
            "The summary API was unavailable. This summary was generated by the program."
            if language == "en" else "未调用或无法使用总结 API，当前内容来自程序摘要。"
        )
    return result
