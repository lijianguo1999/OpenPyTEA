"""Automatic API-assisted mapping from paper input names to local commodities."""
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import urllib.error
import urllib.request

from paper_uq import API, MODEL
from finacial_scenerio.unit_adapter import compatible
from . import HOME, ROOT


def _configuration():
    values = dict(os.environ)
    env_file = ROOT / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            name, sep, value = line.partition("=")
            if sep and name.strip() not in values:
                values[name.strip()] = value.strip().strip("\"'")
    return values


def model_name():
    return _configuration().get("AICODEMIRROR_MAPPING_MODEL", MODEL)


def _settings():
    values = _configuration()
    key = values.get("AICODEMIRROR_API_KEY")
    if not key:
        raise RuntimeError("AICODEMIRROR_API_KEY 未配置")
    return (
        key,
        values.get("AICODEMIRROR_MAPPING_MODEL", MODEL),
        float(values.get("AICODEMIRROR_MAPPING_TIMEOUT_SECONDS", "120")),
    )


def _read_cache(path, digest):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("digest") == digest and isinstance(data.get("result"), dict):
            return data["result"]
    except (OSError, ValueError, TypeError):
        pass
    return None


def _api_result(prompt, key, model, timeout):
    body = json.dumps(
        {
            "model": model,
            "input": prompt,
            "reasoning": {"effort": "high"},
            "max_output_tokens": 2400,
            "stream": False,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        API,
        data=body,
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Responses API HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError("Responses API connection or timeout") from exc
    if payload.get("status", "completed") != "completed":
        raise RuntimeError("Responses API returned an incomplete mapping response")
    text = payload.get("output_text") or "".join(
        part.get("text", "")
        for output in payload.get("output", [])
        if output.get("type") == "message"
        for part in output.get("content", [])
        if part.get("type") == "output_text"
    )
    if not text.strip():
        raise RuntimeError("商品映射 API 未返回结果")
    try:
        return json.loads(text.strip().removeprefix("```json").removesuffix("```"))
    except ValueError as exc:
        raise RuntimeError("商品映射 API 返回的 JSON 无效") from exc


def _validate(result, entry, target_unit, required_commodity=None):
    if not isinstance(result, dict) or set(result) != {
        "commodity_id",
        "confidence",
        "reason",
        "conversion_proxy",
    }:
        raise ValueError("商品映射字段不符合约定")
    commodity = result["commodity_id"]
    if commodity is not None and commodity not in entry["catalog"]:
        raise ValueError("商品映射不在本地数据库目录中")
    if required_commodity and commodity != required_commodity:
        raise ValueError("该参数必须匹配指定商品 " + required_commodity)
    confidence = result["confidence"]
    if type(confidence) not in (int, float) or not 0 <= confidence <= 1:
        raise ValueError("商品映射置信度无效")
    if not isinstance(result["reason"], str) or not result["reason"].strip():
        raise ValueError("商品映射缺少理由")
    proxy = result["conversion_proxy"]
    if proxy is not None:
        if commodity is None:
            raise ValueError("无商品匹配时不能返回单位换算代理")
        if not isinstance(proxy, dict) or set(proxy) != {
            "source_unit",
            "target_unit",
            "factor",
            "relative_uncertainty",
            "source",
        }:
            raise ValueError("单位代理字段不符合约定")
        commodity_units = entry["units_by_commodity"].get(commodity, [])
        if proxy["source_unit"] not in commodity_units or proxy["target_unit"] != target_unit:
            raise ValueError("单位代理与数据库报价或模型单位不匹配")
        if compatible(proxy["source_unit"], target_unit):
            result["conversion_proxy"] = None
            proxy = None
    if proxy is not None:
        factor = proxy["factor"]
        uncertainty = proxy["relative_uncertainty"]
        if (
            type(factor) not in (int, float)
            or not math.isfinite(factor)
            or not 1e-6 <= factor <= 1e6
        ):
            raise ValueError("单位代理换算系数超出允许范围")
        if (
            type(uncertainty) not in (int, float)
            or not math.isfinite(uncertainty)
            or not 0 <= uncertainty <= 1
        ):
            raise ValueError("单位代理不确定性无效")
        if not isinstance(proxy["source"], str) or not proxy["source"].strip():
            raise ValueError("单位代理缺少来源说明")
    return result


def recommend(key_name, target_unit, basis, catalog, required_commodity=None):
    """Return a cached API mapping, or None if the API cannot safely map it."""
    if os.getenv("OPENPYTEA_DISABLE_API_MAPPING") == "1":
        return None
    if not catalog:
        return None
    context = dict(parameter=key_name, target_unit=target_unit, paper_basis=basis, catalog=catalog)
    if required_commodity:
        context["required_commodity_id"] = required_commodity
    validation_context = {
        "catalog": [v["id"] for v in catalog],
        "units_by_commodity": {v["id"]: v["units"] for v in catalog},
    }
    # The same parameter label can mean a different commodity in another
    # process. Keep the extracted physical basis in the cache identity.
    cache_key = dict(
        parameter=key_name,
        target_unit=target_unit,
        paper_basis=basis,
        catalog=catalog,
        required_commodity=required_commodity,
    )
    canonical = json.dumps(cache_key, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(
        ("regional-mapping-v7\n" + model_name() + canonical).encode()
    ).hexdigest()
    path = HOME / "api_cache" / "mappings" / (digest + ".json")
    cached = _read_cache(path, digest)
    if cached is not None:
        try:
            return _validate(cached, validation_context, target_unit, required_commodity)
        except ValueError:
            path.unlink(missing_ok=True)

    prompt = (
        "将论文经济参数映射到给定的本地经济商品目录。参数名称可能是中文、英文、缩写或工程表达。"
        "仅从目录选择 commodity_id，不能创造商品、价格或市场数据。若语义不匹配返回 null。"
        "若所选商品有多个报价单位，且其中某单位与模型单位同维度，仍须检查其他报价单位。"
        "对不兼容维度的报价单位，存在可靠物性换算依据时必须提供 conversion_proxy，即使该商品另有可直接换算的单位。"
        "factor 定义为 1 source_unit 对应多少 target_unit，用于把每 source_unit 的价格除以 factor。"
        "conversion_proxy 的 source 必须说明物性或代理性质，不能编造文献或 URL。"
        "常见燃料允许用典型工程物性作为代理，不必知道单个报价的具体成分。"
        "例如天然气 kg 到能量单位可用典型低位热值，source 明确标注为 API 工程代理，并给较宽的 relative_uncertainty（通常 0.1 至 0.3）。"
        "只有连常见工程代理也无法合理确定时才将 conversion_proxy 设为 null。"
        "source_unit 必须逐字复制所选商品目录的 units 字段，target_unit 必须逐字复制模型目标单位。"
        "relative_uncertainty 是该换算值的一倍相对标准差，范围 0 到 1。仅返回严格 JSON，字段为 commodity_id、confidence、reason、conversion_proxy。"
        "conversion_proxy 若存在必须包含 source_unit、target_unit、factor、relative_uncertainty、source。"
        + (
            f"本次参数已由本地证据确认，commodity_id 必须严格返回 {required_commodity}，不能返回 null 或其他商品。"
            if required_commodity
            else ""
        )
        + "\n"
        + json.dumps(context, ensure_ascii=False)
    )
    try:
        key, model, timeout = _settings()
        result = _validate(
            _api_result(prompt, key, model, timeout),
            validation_context,
            target_unit,
            required_commodity,
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(
            json.dumps(
                {"digest": digest, "model": model, "result": result}, ensure_ascii=False, indent=2
            ),
            encoding="utf-8",
        )
        temp.replace(path)
        return result
    except (OSError, RuntimeError, ValueError, TypeError) as exc:
        logging.warning(
            "Regional commodity mapping failed for %s (%s: %s)", key_name, type(exc).__name__, exc
        )
        raise RuntimeError("API 商品映射暂不可用") from exc
