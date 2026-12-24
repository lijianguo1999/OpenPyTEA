"""Local batch jobs. Select registered papers only, never accept arbitrary paths or API calls."""
from pathlib import Path
from contextlib import closing
import hashlib
import json
import numpy as np
import shutil
from threading import Lock
from uuid import uuid4
from typing import Literal
import logging
import sys
from fastapi import (
    APIRouter,
    BackgroundTasks,
    HTTPException,
    Query,
    Request as FastAPIRequest,
)
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))
from finacial_scenerio.regional_tea import DB, OUT, NORMALIZATION_VERSION
from finacial_scenerio.regional_tea.analysis import publish
from finacial_scenerio.regional_tea.engine import (
    catalog as scenario_catalog,
    factors,
    settings as scenario_settings,
)
from finacial_scenerio.regional_tea.profile import cases, case_paths, mapping_snapshot
from economic_uq import EconomicDatabase, OpenPyTEAAdapter
from economic_uq.openpytea_adapter import select_quotes
from finacial_scenerio.unit_adapter import compatible
from finacial_scenerio.regional_tea.run import (
    latest,
    region_names,
    prepare,
    run,
)
from app.scenarios.summary import generate_summary

router = APIRouter(prefix="/regional-tea")
jobs = {}
lock = Lock()


class Request(BaseModel):
    paper: str
    year: int = Field(ge=2021, le=2024)
    regions: list[str] = Field(min_length=1, max_length=82)
    samples: int = Field(ge=100, le=20000)


class PaperBatchRequest(BaseModel):
    acknowledge_uniform: bool = False
    paper_task_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    version_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    years: list[int] = Field(min_length=1, max_length=4)
    samples: int = Field(default=2000, ge=100, le=20000)


def registered(paper):
    if paper not in cases():
        raise HTTPException(404, "未找到论文目录")
    return case_paths()[paper]


def preflight(paper):
    path = registered(paper)
    try:
        return prepare(path)[1]
    except (
        OSError,
        KeyError,
        ValueError,
        TypeError,
        IndexError,
        AttributeError,
    ) as exc:
        raise HTTPException(422, "论文数据不完整或不兼容，请检查提取文件和经济核对值") from exc


def materialize_paper_version(request, body):
    manager = getattr(request.app.state, "paper_jobs", None)
    if manager is None:
        raise HTTPException(503, "论文分析服务未连接")
    task = manager.tasks.get(body.paper_task_id)
    if not task:
        raise HTTPException(404, "未找到论文提取任务")
    if task.get("status") != "completed" or task.get("proposal") or task.get("question"):
        raise HTTPException(409, "论文版本尚未完成审核")
    version = next(
        (item for item in task.get("versions", []) if item["id"] == body.version_id), None
    )
    if not version:
        raise HTTPException(404, "未找到已审核论文版本")
    validation = version.get("validation") or {}
    economics = validation.get("economics")
    evidence = version.get("economic_evidence")
    if (
        not validation.get("structure")
        or not validation.get("calculated")
        or not economics
        or not evidence
    ):
        raise HTTPException(422, "论文版本缺少完整的 OpenPyTEA 或经济证据校验")
    case_id = f"paper-{body.paper_task_id}-{body.version_id}"
    folder = manager.root / body.paper_task_id / "regional-tea" / case_id
    if folder.exists():
        manifest_path = folder / "paper_manifest.json"
        if not manifest_path.is_file():
            raise HTTPException(409, "论文区域计算包状态异常")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest != {"task_id": body.paper_task_id, "version_id": body.version_id}:
            raise HTTPException(409, "论文区域计算包版本不匹配")
    else:
        folder.mkdir(mode=0o700, parents=True)
        files = {
            "project.json": version["project"],
            "parameters.json": evidence,
            "publication.json": {"file": task.get("file")},
            "provenance.json": version.get("provenance", []),
            "comparison.json": economics,
            "validation.json": validation,
            "paper_manifest.json": {"task_id": body.paper_task_id, "version_id": body.version_id},
        }
        try:
            for name, value in files.items():
                temporary = folder / (name + ".tmp")
                temporary.write_text(
                    json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2),
                    encoding="utf-8",
                )
                temporary.replace(folder / name)
        except (OSError, TypeError, ValueError) as exc:
            shutil.rmtree(folder, ignore_errors=True)
            raise HTTPException(422, "无法准备论文区域计算输入") from exc
    return case_id, folder


def paper_batch_preflight(request, body):
    if len(set(body.years)) != len(body.years) or any(
        year not in range(2021, 2025) for year in body.years
    ):
        raise HTTPException(422, "年份重复或超出 2021–2024 的计算范围")
    paper, case_path = materialize_paper_version(request, body)
    try:
        _, profile = prepare(case_path)
    except (OSError, KeyError, ValueError, TypeError, IndexError, AttributeError) as exc:
        raise HTTPException(422, "论文数据不完整或不兼容，请检查提取文件和经济核对值") from exc
    # Keep the preflight's mapping decisions stable for every year and region in
    # the submitted batch. The snapshot is tied to hashes of the source inputs.
    snapshot = mapping_snapshot(profile)
    mapping_path = case_path / "economic_mapping.json"
    try:
        temporary = mapping_path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(snapshot, ensure_ascii=False, allow_nan=False, indent=2),
            encoding="utf-8",
        )
        temporary.replace(mapping_path)
    except (OSError, TypeError, ValueError) as exc:
        raise HTTPException(500, "无法保存本批次的经济商品映射") from exc
    errors = list(profile["errors"])
    regions_by_year = {}
    catalogs = {}
    for year in body.years:
        regions = list(region_names(year))
        regions_by_year[year] = regions
        if not regions:
            errors.append(f"{year} 年没有可用地区数据")
        try:
            with EconomicDatabase(DB) as db:
                available = catalogs[year] = scenario_catalog(db, year)
            if set(regions) - available.keys():
                errors.append(f"{year} 年部分地区缺少可用经济情景")
            for route in profile["routes"]:
                if route.get("year") and not profile["errors"]:
                    factors(route, year)
        except (OSError, KeyError, ValueError, TypeError) as exc:
            errors.append(f"{year} 年前置检查失败：{exc}")
    profile["variation"] = []
    profile["economic_mapping"] = mapping_summary(profile)
    try:
        quote_coverage = regional_quote_coverage(profile, body.years, regions_by_year, catalogs)
        profile["variation"] = regional_variation(profile, quote_coverage, regions_by_year)
        profile["economic_mapping"] = mapping_summary(
            profile, quote_coverage, sum(map(len, regions_by_year.values())))

        for route in profile.get("routes", []):
            for item in route.get("items", []):
                if item.get("commodity") != "electricity":
                    continue
                quote = quote_coverage.get((route["id"], item["key"]), {})
                if quote.get("available", 0) < quote.get("total", 0):
                    missing = quote.get("missing_regions", [])
                    examples = "、".join(missing[:4])
                    errors.append(
                        f"{route['id']} · {item['key']} 缺少目标地区电力情景报价或代理"
                        + (f"（{examples} 等）" if examples else "")
                    )
    except (OSError, KeyError, ValueError, TypeError, ArithmeticError) as exc:
        errors.append(f"地区报价检查失败：{exc}")
    return paper, case_path, profile, regions_by_year, list(dict.fromkeys(errors))


def mapping_summary(profile, quote_coverage=None, opportunity_count=0):
    """Expose mapped commodities separately from actual regional quote coverage."""
    quote_coverage = quote_coverage or {}
    items = []
    for route in profile.get("routes", []):
        for item in route.get("items", []):
            annual_cost = item.get("economic_type") == "annual_amount"
            fixed = item.get("price_mode") == "fixed"
            if item.get("kind") != "input" and not annual_cost and not fixed:
                continue
            commodity = item.get("commodity")
            advice = item.get("mapping_advice") or {}
            status = (
                "fixed" if fixed else
                "paper_fallback"
                if item.get("kind") == "input" and not commodity
                else "paper_migration"
                if not commodity
                else "api_suggested"
                if advice
                else "mapped"
            )
            coverage = quote_coverage.get((route["id"], item["key"]), {})
            items.append(
                dict(
                    route=route["id"],
                    route_name=route["name"],
                    key=item["key"],
                    unit=item.get("unit"),
                    commodity=commodity,
                    status=status,
                    method=item.get("migration_method", "paper_index"),
                    confidence=advice.get("confidence"),
                    distinct_by_year={
                        str(year): len(set(values.values()))
                        for year, values in coverage.get("quotes", {}).items()
                    },
                    quote_available=coverage.get("available", 0),
                    quote_total=coverage.get("total", 0),
                    quote_missing_regions=coverage.get("missing_regions", []),
                    reason="用户固定价，仅按目标年换汇。" if fixed else advice.get("reason")
                    or (
                        "已匹配经济商品；具体地区是否有兼容单位报价需看地区报价覆盖统计，缺价时将沿用论文迁移值。"
                        if commodity
                        else "未匹配本地经济商品，年度费用按论文成本基准迁移，本地商品报价不会直接替换该项。"
                        if annual_cost
                        else "未匹配本地经济商品，将沿用论文投入价格，地区间不体现该项投入的市场价格差异。"
                    ),
                )
            )
    quote_available = sum(row["quote_available"] for row in items)
    quote_total = sum(row["quote_total"] for row in items)
    fixed_count = sum(row["status"] == "fixed" for row in items)
    modeled_quote_total = (len(items) - fixed_count) * opportunity_count
    return dict(
        mapped=sum(row["status"] == "mapped" for row in items),
        fixed=fixed_count,
        api_suggested=sum(row["status"] == "api_suggested" for row in items),
        paper_fallback=sum(row["status"] == "paper_fallback" for row in items),
        paper_migration=sum(row["status"] == "paper_migration" for row in items),
        total=len(items),
        quote_available=quote_available,
        quote_total=quote_total,
        quote_missing=max(0, quote_total - quote_available),
        quote_coverage=quote_available / quote_total if quote_total else None,
        modeled_quote_available=quote_available,
        modeled_quote_total=modeled_quote_total,
        modeled_quote_coverage=(
            quote_available / modeled_quote_total if modeled_quote_total else None
        ),
        items=items,
    )


def regional_quote_coverage(profile, years, regions_by_year, catalogs=None):
    """Compare prices after unit, currency and donor conversions in each year."""
    rows = {}
    with EconomicDatabase(DB) as db:
        adapter = OpenPyTEAAdapter(db)
        for year in years:
            jobs_by_region = catalogs[year] if catalogs is not None else scenario_catalog(db, year)
            db.eu_power = {}
            for route in profile.get("routes", []):
                items = [item for item in route.get("items", [])
                         if item.get("commodity") and item.get("price_mode") != "fixed"
                         and (item.get("kind") == "input" or item.get("economic_type") == "annual_amount")]
                if not items:
                    continue
                for region in regions_by_year[year]:
                    job = jobs_by_region.get(region)
                    opts = scenario_settings(db, job, route, year) if job else {}
                    for item in items:
                        key = item["key"]
                        row = rows.setdefault((route["id"], key), {
                            "available": 0, "total": 0, "missing_regions": [], "quotes": {}, "effective": {},
                        })
                        quotes = row["quotes"].setdefault(year, {})
                        effective = row["effective"].setdefault(year, {})
                        row["total"] += 1
                        selected = opts.get("commodities", {}).get(key, item["commodity"])
                        donor = opts.get("power_region", region) if selected == "electricity" else region
                        proxy = opts.get("proxies", {}).get(selected)
                        if proxy:
                            donor = proxy.get("source", region)
                        variant = opts.get("tariff") if selected == "electricity" else None
                        candidates = db.get_scenario(donor, year, selected, variant) if job else []
                        ref = item.get("reference_eur_kg")
                        target = "kg" if ref else item.get("target_unit")
                        conversion = item.get("unit_conversion_proxy")
                        candidates = select_quotes(candidates, target, conversion)
                        if len(candidates) > 1:
                            raise ValueError(f"{region} · {year} · {key} 存在多条适用报价")
                        if not candidates:
                            row["missing_regions"].append(f"{region} · {year}")
                            if selected != "electricity":
                                base = item.get("year_info", {}).get("effective_year")
                                effective[region] = round(item["value"] * factors(
                                    route, year, operating_year=base)["cpi"], 12)
                            continue
                        price = candidates[0]
                        fx = {"CNY": 1 / opts["cny_per_usd"]} if price.currency == "CNY" else {}
                        use_proxy = (conversion and conversion.get("source_unit") == price.unit
                                     and conversion.get("target_unit") == target
                                     and not compatible(price.unit, target))
                        config, _ = adapter.convert(price, currency="USD", fx=fx,
                            unit=price.unit if use_proxy else target, enable_uncertainty=False)
                        value = config["price"]
                        if use_proxy:
                            value /= float(conversion["factor"])
                        if proxy:
                            value *= proxy["factor"]
                        quotes[region] = round(value, 12)
                        effective[region] = round(item["value"] * value / ref if ref else value, 12)
                        row["available"] += 1
    return rows


def regional_variation(profile, coverage, regions_by_year):
    """Count distinct full price vectors. Never count a change of year as a regional difference."""
    result = []
    for year, regions in regions_by_year.items():
        by_route = []
        columns = []
        missing = False
        for route in profile.get("routes", []):
            rid = route.get("id")
            prices = [v["effective"][year] for (r, _), v in coverage.items() if r == rid]
            missing |= any(len(v["quotes"][year]) < len(regions)
                           for (r, _), v in coverage.items() if r == rid)
            missing |= any(m.get("kind") == "input" and not m.get("commodity")
                           and m.get("price_mode") != "fixed" for m in route.get("items", []))
            columns.extend(prices)
            groups = len({tuple(col.get(region) for col in prices) for region in regions})
            by_route.append(dict(route=rid, groups=groups))
        count = len({tuple(col.get(region) for col in columns) for region in regions})
        # A partial match is still useful, but cannot justify an unattended comparison.
        level = ("none" if count <= 1 else "limited"
                 if missing or any(r["groups"] < len(regions) for r in by_route) else "full")
        result.append(dict(year=year, level=level, groups=count, regions=len(regions), routes=by_route))
    return result


@router.get("")
def catalog():
    return dict(
        papers=cases(),
        regions=region_names(2024),
    )


@router.get("/preview")
def preview(paper: str, year: int = Query(ge=2021, le=2024), full: bool = False):
    profile = preflight(paper)
    result = latest(paper, year, full)
    if result and (
        not profile["ready"]
        or any(
            profile.get(k) != result["profile"].get(k)
            for k in ("hashes", "advice_hash", "normalization_version", "publication")
        )
    ):
        result = None
    if result:
        for region in result["regions"]:
            for route in region["routes"]:
                for row in route["mapping"]:
                    # Full factors, evidence and samples remain in the downloadable audit.
                    for key in (
                        "parts",
                        "proxy",
                        "source",
                        "sample",
                        "db_scores",
                        "db_reason",
                        "factors",
                    ):
                        row.pop(key, None)
                    if "audit" in row:
                        row["audit"] = {"price_id": row["audit"]["price_id"]}
    return dict(profile=profile, result=result)


def work(uid, body):
    def update(done, name):
        with lock:
            jobs[uid].update(done=done, message="正在计算" + name)

    try:
        folder = run(
            registered(body.paper),
            body.year,
            body.regions,
            body.samples,
            progress=update,
        )
        with lock:
            jobs[uid].update(run=folder.name, done=len(body.regions), message="核对折现成本及方差贡献")
        try:
            aid = publish.analyze(folder)
            with lock:
                jobs[uid].update(analysis_id=aid, message="生成工作簿与离线报告")
            publish.export(aid)
        except Exception:
            logging.exception("Postprocessing failed")
            with lock:
                jobs[uid].update(status="complete", warning="计算结果已保存，分析或导出失败。可以单独重试。")
            return
        with lock:
            jobs[uid].update(
                status="complete",
                message="计算完成",
                done=len(body.regions),
                run=folder.name,
            )
    except Exception:
        logging.exception("Regional LCOP job failed")
        with lock:
            jobs[uid].update(
                status="failed",
                message="情景计算失败，请检查系谱、报价及引擎日志",
            )


def work_paper_batch(uid, body, paper, case_path):
    regions_by_year = {year: list(region_names(year)) for year in body.years}
    total = sum(len(regions) for regions in regions_by_year.values())
    completed = 0
    results = {}
    try:
        for year in body.years:
            with lock:
                jobs[uid].update(year=year, message=f"正在准备 {year} 年价格和地区数据")

            def update(_index, region_name):
                nonlocal completed
                completed += 1
                with lock:
                    jobs[uid].update(
                        done=completed,
                        total=total,
                        year=year,
                        message=f"{year} 年 · 正在计算 {region_name}",
                    )

            folder = run(case_path, year, regions_by_year[year], body.samples, progress=update)
            aid = publish.analyze(folder)
            publish.export(aid)
            results[str(year)] = {"run": folder.name, "analysis_id": aid}
            with lock:
                jobs[uid].update(results=results.copy(), message=f"{year} 年分析与导出完成")
        with lock:
            jobs[uid].update(status="complete", done=total, total=total, message="全部所选年份计算完成")
    except Exception:
        logging.exception("Paper multi-year regional LCOP job failed")
        with lock:
            jobs[uid].update(
                status="failed",
                results=results.copy(),
                done=completed,
                total=total,
                message="区域计算失败。已完成年份的结果仍可查看。",
            )


def work_paper_batch_and_release(uid, body, paper, case_path, manager):
    try:
        work_paper_batch(uid, body, paper, case_path)
    finally:
        manager.regional_batches.discard(body.paper_task_id)


@router.post("/batches", status_code=202)
def submit_paper_batch(
    body: PaperBatchRequest, background: BackgroundTasks, request: FastAPIRequest
):
    paper, case_path, profile, regions_by_year, errors = paper_batch_preflight(request, body)
    if errors:
        raise HTTPException(422, "区域计算前置检查未通过：" + "；".join(errors[:8]))
    if not body.acknowledge_uniform and any(v["level"] == "none" for v in profile["variation"]):
        raise HTTPException(409, "存在无地区报价差异的年份，请先确认仍要计算。")
    uid = uuid4().hex
    total = sum(len(regions) for regions in regions_by_year.values())
    with lock:
        if any(value["status"] == "running" for value in jobs.values()):
            raise HTTPException(409, "已有区域试算正在运行")
        while len(jobs) >= 100:
            jobs.pop(next(iter(jobs)))
        jobs[uid] = dict(
            status="running",
            paper=paper,
            years=body.years,
            samples=body.samples,
            year=None,
            done=0,
            total=total,
            results={},
            message="准备批量试算",
        )
    manager = request.app.state.paper_jobs
    manager.regional_batches.add(body.paper_task_id)
    background.add_task(work_paper_batch_and_release, uid, body, paper, case_path, manager)
    return dict(id=uid, paper=paper, years=body.years, total=total)


@router.post("/batches/preflight")
def preflight_paper_batch(body: PaperBatchRequest, request: FastAPIRequest):
    paper, _, profile, regions_by_year, errors = paper_batch_preflight(request, body)
    return dict(
        paper=paper,
        years=body.years,
        ready=not errors,
        errors=errors,
        region_counts={str(year): len(regions) for year, regions in regions_by_year.items()},
        variation=profile["variation"],
        economic_mapping=profile["economic_mapping"],
        profile={
            key: profile[key]
            for key in ("name", "ready", "grade", "routes", "gaps", "notes", "publication")
            if key in profile
        },
    )


@router.post("/jobs", status_code=202)
def submit(body: Request, background: BackgroundTasks):
    if len(set(body.regions)) != len(body.regions) or set(body.regions) - set(
        region_names(body.year)
    ):
        raise HTTPException(422, "地区重复或超出试算范围")
    if not preflight(body.paper)["ready"]:
        raise HTTPException(422, "论文经济结构需复核")
    uid = uuid4().hex
    with lock:
        if any(v["status"] == "running" for v in jobs.values()):
            raise HTTPException(409, "已有试算正在运行")
        while len(jobs) >= 100:
            jobs.pop(next(iter(jobs)))
        jobs[uid] = dict(status="running", done=0, message="准备年度价格和代理")
    background.add_task(work, uid, body)
    return dict(id=uid)


@router.get("/jobs/{uid}")
def poll(uid: str):
    with lock:
        if uid not in jobs:
            raise HTTPException(404, "任务不存在或服务已重启")
        return dict(jobs[uid])


@router.get("/file")
def download(
    paper: str,
    year: int,
    run_id: str,
    kind: Literal[
        "report.md",
        "summary.csv",
        "scenario_profile.json",
        "economic_profile.json",
        "results.json",
    ],
):
    path = run_folder(paper, year, run_id) / kind
    if not path.is_file():
        raise HTTPException(404, "文件不存在")
    return FileResponse(path, filename=f"{paper}-{year}-{kind}")


def run_folder(paper, year, run_id):
    registered(paper)
    if (
        len(run_id) != 32
        or any(c not in "0123456789abcdef" for c in run_id)
        or year not in range(2021, 2025)
    ):
        raise HTTPException(404)
    return OUT / paper / str(year) / run_id


@router.get("/distribution")
def distribution(
    paper: str,
    year: int,
    run_id: str,
    region: str,
    route: str,
    experiment: Literal["E0", "E1", "E2", "E3", "E4"],
    subtract: str | None = None,
):
    """Only open one region of an existing run, never re-sample."""
    folder = run_folder(paper, year, run_id)
    profile_file = folder / "scenario_profile.json"
    if region not in region_names(year) or not profile_file.is_file():
        raise HTTPException(404, "未找到地区结果")
    profile = json.loads(profile_file.read_text(encoding="utf-8"))
    routes = {v["id"] for v in profile["routes"]}
    if route not in routes or (subtract is not None and subtract not in routes):
        raise HTTPException(404, "未知路线")
    if subtract is not None and (
        not profile.get("comparable") or profile.get("grade") == "C" or subtract == route
    ):
        raise HTTPException(422, "该组合不支持配对比较")
    try:
        with np.load(folder / region / "samples.npz", allow_pickle=False) as samples:
            values = samples[f"{experiment}__{route}"]
            if subtract is not None:
                values = values - samples[f"{experiment}__{subtract}"]
    except (OSError, KeyError, ValueError) as exc:
        raise HTTPException(404, "未找到完整的地区样本") from exc
    # Bound the number of bins even for outlying commodity prices.
    step = 25 * max(1, int(np.ceil(np.ptp(values) / (25 * 300))))
    index, counts = np.unique(np.floor(values / step), return_counts=True)
    return dict(
        n=len(values),
        step=step,
        mean=float(values.mean()),
        std=float(values.std()),
        p50=float(np.median(values)),
        box=np.percentile(values, [0, 25, 50, 75, 100]).tolist(),
        bins=np.column_stack(((index + 0.5) * step, counts)).tolist(),
    )


@router.get("/analyses")
def list_analyses(paper: str | None = None, year: int | None = None):
    return [
        v
        for v in publish.catalog()
        if (not paper or v["paper"] == paper) and (not year or v["year"] == year)
    ]


def analysis_info(analysis_id):
    record = next((v for v in publish.catalog() if v["analysis_id"] == analysis_id), None)
    if not record:
        raise HTTPException(404, "未找到分析记录")
    return record


@router.get("/analyses/{analysis_id}")
def analysis_result(analysis_id: str):
    info = analysis_info(analysis_id)
    d = publish.read(publish.BASE / analysis_id / "data.json")
    with closing(publish.connection()) as db:
        d["files"] = {
            r[0]: Path(r[1]).name
            for r in db.execute(
                "select kind,path from artifacts where analysis_id=?", (analysis_id,)
            )
        }
    d["status"] = info["status"]
    path = case_paths().get(d["paper"])
    d["historical"] = bool(d.get("inputs")) and (
        not path
        or (d.get("source") == "regional" and d.get("normalization_version") != NORMALIZATION_VERSION)
        or any(
            not (path / (k + ".json")).exists()
            or hashlib.sha256((path / (k + ".json")).read_bytes()).hexdigest() != v
            for k, v in d["inputs"].items()
        )
    )
    from fastapi import Response

    return Response(publish.encode(d), media_type="application/json")


@router.get("/analyses/{analysis_id}/regions/{region_id}")
def analysis_region(analysis_id: str, region_id: str):
    analysis_info(analysis_id)
    for reg in publish.read(publish.BASE / analysis_id / "data.json")["regions"]:
        if reg["id"] == region_id:
            return reg
    raise HTTPException(404, "未找到地区")


@router.post("/analyses/{analysis_id}/summary")
def analysis_summary(analysis_id: str, language: Literal["zh-CN", "en"] = "zh-CN"):
    """Summarize a completed regional LCOP analysis without changing its data."""
    analysis_info(analysis_id)
    data = publish.read(publish.BASE / analysis_id / "data.json")
    rows = []
    for region in data.get("regions", []):
        # New analysis artifacts store route rows under ``rows``. Keep
        # compatibility with the older ``routes`` shape as well.
        for route in region.get("routes", []) or region.get("rows", []):
            stat = (route.get("stats") or {}).get("E4") or (route.get("stats") or {}).get("mean")
            if not stat:
                continue
            costs = route.get("costs") or route.get("cost") or {}
            rows.append({
                "status": "completed" if stat else route.get("status", "completed"),
                "route": route.get("id") or route.get("route", ""),
                "scenario": {"region": region.get("name", region.get("id", "")), "year": data.get("year")},
                "unit": f"{route.get('currency', data.get('currency', 'USD'))}/t",
                "product": route.get("product", ""),
                "gaps": [],
                "result": {
                    "lcop": stat.get("p50", stat.get("mean")),
                    "capex": costs.get("capital", costs.get("fixed_capital")),
                    "fixed_opex": costs.get("operation", costs.get("fixed_opex")),
                    "variable_opex": costs.get("credit", costs.get("electricity_kWh")),
                },
            })
    if not rows:
        raise HTTPException(422, "没有可用于总结的地区 LCOP 结果")
    return generate_summary({"status": "completed", "rows": rows}, language)


@router.get("/analyses/{analysis_id}/files/{kind}")
def analysis_file(analysis_id: str, kind: str):
    info = analysis_info(analysis_id)
    with closing(publish.connection()) as db:
        item = db.execute(
            "select path,sha256 from artifacts where analysis_id=? and kind=?", (analysis_id, kind)
        ).fetchone()
    if not item:
        raise HTTPException(404, "未找到附件")
    path = (ROOT / item[0]).resolve()
    if not path.is_relative_to(ROOT / "outputs") or not path.is_file():
        raise HTTPException(404)
    if hashlib.sha256(path.read_bytes()).hexdigest() != item[1]:
        raise HTTPException(409, "文件已更新，请重新生成分析")
    return FileResponse(path, filename=f"{info['paper']}-{info['year']}-{path.name}")
