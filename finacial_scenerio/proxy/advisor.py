"""Constrained and cached proxy advice. Only region codes, years and specifications leave the host."""
import hashlib
import json
from pathlib import Path

from paper_uq import API, MODEL, ROOT, save, read

HOME = Path(__file__).resolve().parent
YEARS = (2021, 2022, 2023, 2024)


def evidence(db, group):
    cn = group == "CN"
    material = group == "materials"
    prefix = "CN" if cn else "EU"
    catalog = dict(
        db.db.execute(
            "SELECT region_id,name FROM regions WHERE region_id LIKE ? ORDER BY region_id",
            (prefix + "-%",),
        )
    )
    sources, gaps = {}, {}
    for item in ["carbon_dioxide", "activated_carbon"] if material else ["electricity"]:
        for year in YEARS:
            rows = db.db.execute(
                "SELECT region_id,variant FROM economic_prices WHERE year=? AND commodity_id=? AND region_id LIKE ?",
                (year, item, prefix + "-%"),
            )
            available = {
                r for r, v in rows if material or cn or v in ("IG", "IF", "IE", "ID", "IC")
            }
            candidates = (
                available
                if material
                else (
                    available - {"CN-GD", "CN-SN", "CN-NM", "CN-LN", "CN-SD", "CN-TJ"}
                    if cn
                    else {
                        r
                        for r, in db.db.execute(
                            "SELECT region_id FROM economic_prices WHERE year=? AND commodity_id='electricity' AND variant='IG'",
                            (year,),
                        )
                    }
                )
            )
            sources.setdefault(item, {})[year] = sorted(candidates)
            for r in sorted(catalog.keys() - available):
                gaps.setdefault(item + "/" + r, []).append(year)
    return dict(regions=catalog, candidates=sources, missing=gaps)


def prompt(data, material):
    spec = (
        "欧洲外购纯CO2（库内通用CO2规格和交付条件不明），指定Norit活性炭（库内普通活性炭），均按kg。可选paper表示论文2020美元价按美国CPI迁移，适合无法合理匹配商品或供应边界的情形。"
        if material
        else "工业电力，年用电183940及318240 MWh。中国两部制110 kV，欧洲Eurostat IG，X_VAT。禁止用论文未来风电。"
    )
    return f"""为D01制CO筛查选择经济代理。{spec}
每个missing键仅给一条适用于所列年份的建议。方法可选donor（单一相似地区，须在该商品每个所列年份的candidates内）、median（当年候选池中位数，缺少可靠可比对象时优先）。禁止跨年取价、外查、报价或编造证据。仅作待复核假设。请考虑供电结构、市场、地区差异或物料规格及运输限制，避免仅凭接壤。地理代表性G取4(部分相似)或5(弱，median必须5)，规格S取1到5整数，1最贴合5最弱。只返回JSON对象，键与missing完全一致，每个值仅含method, donor(地区代码或null), G, S, reason(中文简述选择和局限，60字内)。
""" + json.dumps(
        data, ensure_ascii=False, sort_keys=True
    )


def validate(data, result):
    if not isinstance(result, dict) or result.keys() != data["missing"].keys():
        raise ValueError("Incomplete coverage")
    for key, years in data["missing"].items():
        item, _ = key.split("/")
        row = result[key]
        if set(row) != {"method", "donor", "G", "S", "reason"}:
            raise ValueError(key)
        if not isinstance(row["reason"], str) or not 1 <= len(row["reason"].strip()) <= 180:
            raise ValueError(key)
        if any(type(row[a]) != int or not lo <= row[a] <= 5 for a, lo in (("G", 4), ("S", 1))):
            raise ValueError(key)
        if row["method"] == "donor":
            if not all(row["donor"] in data["candidates"][item][y] for y in years):
                raise ValueError(key)
        elif row["donor"] is not None or not (
            row["method"] == "median"
            and row["G"] == 5
            or row["method"] == "paper"
            and item != "electricity"
        ):
            raise ValueError(key)


def advice(db, group, refresh=False):
    data = evidence(db, group)
    msg = prompt(data, group == "materials")
    digest = hashlib.sha256((MODEL + msg).encode()).hexdigest()
    path = HOME / "api_cache" / (group + ".json")
    if refresh:
        from dotenv import dotenv_values
        import requests

        key = dotenv_values(ROOT / ".env", interpolate=False).get("AICODEMIRROR_API_KEY")
        if not key:
            raise ValueError("Missing API key")
        r = requests.post(
            API,
            headers={"Authorization": "Bearer " + key},
            json=dict(model=MODEL, input=msg, reasoning={"effort": "high"}),
            timeout=(15, 300),
            allow_redirects=False,
        )
        r.raise_for_status()
        body = r.json()
        answer = body.get("output_text") or "".join(
            c.get("text", "")
            for o in body["output"]
            if o["type"] == "message"
            for c in o["content"]
        )
        result = json.loads(answer.strip().removeprefix("```json").removesuffix("```"))
        validate(data, result)
        save(
            path,
            dict(
                model=MODEL,
                endpoint=API,
                returned_model=body.get("model"),
                created_at=body.get("created_at"),
                effort="high",
                digest=digest,
                evidence=data,
                result=result,
            ),
        )
    cached = read(path)
    if cached["digest"] != digest:
        raise ValueError("Stale advice for " + group)
    validate(data, cached["result"])
    return {
        k: dict(v, model=MODEL, digest=digest, years=data["missing"][k], review="待复核")
        for k, v in cached["result"].items()
    }
