"""构建论文地区经济分析档案，并在计算前核验输入。

前置检查不依赖目录名称来猜测参数。特别是不能根据费用合计反推具体商品价格。
本模块把论文项目、经济证据、系谱和验证快照整理成后续地区化计算所需的 profile。
"""
from bisect import bisect_right
import hashlib
import json
import math
import os
import re
from pathlib import Path
import paper_uq as uq
from finacial_scenerio.unit_adapter import (
    compatible,
    convert_input,
    daily_product_kg,
    operating_days,
    scale,
)
from scenario_uq.openpytea_runner import plant
from . import CASES, ROOT, NORMALIZATION_VERSION
from .normalization import CPI, CEPCI, FX, normalize_years, publication, units_per_tonne
from . import economics
from . import auto_mapping
from .adaptations import identify, NOTES, apply_priors

# 论文计算包中用于地区适配的核心文件名。验证快照单独读取，因为部分旧案例没有该文件。
FILES = (
    "project",
    "parameters",
    "provenance",
    "comparison",
)
# 欧洲电力负荷档位的边界。后续按路线年用电量确定地区电价档位。
BANDS = ("IA", "IB", "IC", "ID", "IE", "IF", "IG")


def case_paths():
    """发现可运行的论文案例和 Paper Analysis 已审核版本的物化目录。"""
    found = {}
    # 兼容仓库案例目录及剩余测试案例目录。
    for folder in (CASES, ROOT / "outputs/hybrid-api-cli-remaining-5"):
        if not folder.is_dir():
            continue
        for p in folder.iterdir():
            if (
                p.is_dir()
                and not p.is_symlink()
                and re.fullmatch(r"[\w.-]+", p.name)
                and (p / "project.json").is_file()
            ):
                if p.name in found:
                    raise ValueError("论文目录 ID 重复 " + p.name)
                found[p.name] = p
    # Paper Analysis 已审核版本由后端物化到私有任务目录。
    # 仅接收文件齐全且带有 manifest 的包，避免读取未完成或来源不明的目录。
    paper_root = Path(os.getenv("OPENPYTEA_PAPER_JOBS", "~/.openpytea/paper-projects")).expanduser()
    if paper_root.is_dir() and not paper_root.is_symlink():
        for task_dir in paper_root.iterdir():
            if not task_dir.is_dir() or task_dir.is_symlink():
                continue
            regional = task_dir / "regional-tea"
            if not regional.is_dir() or regional.is_symlink():
                continue
            for path in regional.iterdir():
                if (
                    not path.is_dir()
                    or path.is_symlink()
                    or not re.fullmatch(r"paper-[0-9a-f]{32}-[0-9a-f]{32}", path.name)
                    or path.name in found
                    or not all((path / (name + ".json")).is_file() for name in FILES)
                    or not (path / "validation.json").is_file()
                    or not (path / "paper_manifest.json").is_file()
                ):
                    continue
                found[path.name] = path
    # 兼容本地尚未运行的提取包，但要求配套地区分析 profile 已存在。
    for folder in (ROOT / "outputs").glob("hybrid-api-cli-unrun"):
        for path in folder.iterdir():
            if (
                path.is_symlink()
                or not path.is_dir()
                or not re.fullmatch(r"[\w.-]+", path.name)
                or path.name in found
            ):
                continue
            if (
                all((path / (k + ".json")).is_file() for k in FILES)
                and (ROOT / "outputs/regional-tea" / path.name / "scenario_profile.json").exists()
            ):
                found[path.name] = path
    return found


def cases():
    """返回所有已发现案例的排序名称。"""
    return sorted(case_paths())


def check_raw(raw, v, unit, daily, days, *, audit=None):
    """按论文证据独立复算运行日用量、单价和总费用。daily 为 kg/运行日。"""
    converted = convert_input(raw, unit, daily, days)
    if not math.isclose(converted.consumption, v["consumption"], rel_tol=1e-6):
        raise ValueError(
            f"用量与生产基准不一致，按原文应为 {converted.consumption:g}，模型为 {v['consumption']:g} {unit}/运行日"
        )
    if not math.isclose(converted.price, v["price"], rel_tol=1e-6):
        raise ValueError("论文价格与引擎单价不一致")
    if not math.isclose(
        converted.daily_cost, v["consumption"] * v["price"], rel_tol=1e-6, abs_tol=1e-10
    ):
        raise ValueError("论文与引擎运行日费用不一致")
    if audit is not None:
        audit.update(
            provider="pint",
            source_unit=converted.source_unit,
            target_unit=unit,
            basis=raw["basis"],
            daily_cost=converted.daily_cost,
            formula=converted.formula,
        )
    return converted.source_daily


def legacy_scores(case):
    """仅当输入与已审定的 D01 案例完全一致时复用其系谱评分。"""
    if not uq.CASE.is_dir() or any(
        uq.read(case / (k + ".json")) != uq.read(uq.CASE / (k + ".json"))
        for k in FILES
        if k != "project"
    ):
        return {}
    if uq.read(case / "project.json")["plants"] != uq.read(uq.CASE / "project.json")["plants"]:
        return {}
    try:
        items = uq.evidence(case)
    except (KeyError, TypeError, ValueError, StopIteration):
        return {}
    digest = hashlib.sha256(uq.prompt(items).encode()).hexdigest()
    if digest != uq.read(uq.HOME / "D01/api_call_metadata.json")["evidence_hash"]:
        return {}
    return uq.validate(
        items,
        uq.read(uq.HOME / "D01/pedigree_assessment.json"),
    )


def prior(kind, source):
    """根据参数类型和证据文字，给缺少专门评分的项分配初始系谱先验。"""
    if kind in ("fixed_capital", "fixed_opex"):
        return "PM-07", [3, 3, 3, 4], "整厂工程估值，包含未拆分费用的可能性"
    if kind == "residual":
        return "PM-06", [4, 5, 5, 5], "汇总费用减可核实费用，组成未知"
    if re.search("假设|情景|assum", source, re.I):
        return "PM-08", [4, 3, 3, 4], "情景假设"
    if not source or re.search("反推|推导|估算", source):
        return "PM-06", [3, 3, 3, 4], "推导或证据不完整"
    return "PM-05", [2, 2, 3, 3], "按论文报价处理，规格与交付条件待核实"


def record(
    route,
    key,
    kind,
    value,
    currency,
    unit,
    source,
    legacy,
    **details,
):
    """生成统一的经济参数记录，供地区映射、抽样和审计使用。"""
    uid = route + "/" + key
    matrix, levels, reason = prior(kind, source)
    score = legacy.get(
        uid,
        dict(
            matrix=matrix,
            scores=dict(zip("RCSB", levels)),
            reason=reason,
        ),
    )
    return dict(
        id=uid,
        route=route,
        key=key,
        kind=kind,
        value=float(value),
        unit=currency + ("/" + unit if unit else ""),
        target_unit=unit,
        source=source,
        matrix=score["matrix"],
        scores=score["scores"],
        reason=score["reason"],
        commodity=economics.ALIASES.get(key.lower()),
        **details,
    )


def mapping_inputs(case):
    return {
        k: hashlib.sha256((case / (k + ".json")).read_bytes()).hexdigest()
        for k in (*FILES, "validation")
        if (case / (k + ".json")).is_file()
    }


def saved_mappings(case, input_hashes):
    try:
        snapshot = json.loads((case / "economic_mapping.json").read_text(encoding="utf-8"))
        if snapshot.get("version") == 2 and snapshot.get("input_hashes") == input_hashes:
            return {(row["route_name"], row["key"]): row for row in snapshot["mappings"]}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        pass
    return {}


def load(case):
    """读取论文案例并建立地区 LCOP 计算档案。

    返回原始项目和 profile。profile.errors 中的项目会阻止地区批次启动，
    notes 和 gaps 则记录需要解释的假设或未覆盖费用。
    """
    case = case.resolve()
    if not re.fullmatch(r"[\w.-]+", case.name):
        raise ValueError("请使用有效的论文目录名")
    # 统一读取项目、经济参数、来源系谱和论文经济比较结果。
    data = {k: uq.read(case / (k + ".json")) for k in FILES}
    validation = uq.read(case / "validation.json") if (case / "validation.json").is_file() else {}
    input_hashes = mapping_inputs(case)
    frozen_mappings = saved_mappings(case, input_hashes)
    # Carry forward only unedited inputs from the immediate parent of a paper scenario.
    # A new version has a different package hash, even for one added line.
    scenario = validation.get("scenario") or {}
    parent = scenario.get("base", "")
    if (not frozen_mappings and re.fullmatch(r"paper-[a-f0-9]{32}-[a-f0-9]{32}", case.name)
            and re.fullmatch(r"[a-f0-9]{32}", parent)):
        previous = case.with_name(case.name.rsplit("-", 1)[0] + "-" + parent)
        if previous.is_dir():
            inherited = saved_mappings(previous, mapping_inputs(previous))
            excluded = {(data["project"]["plants"][c["route"]]["name"], c["key"])
                        for c in scenario["changes"] if c["op"] != "finance"}
            frozen_mappings = {k: v for k, v in inherited.items() if k not in excluded}
    # 建立快速查询索引，并检查来源路径、OpenPyTEA 校验和论文经济核对状态。
    project = data["project"]
    prov = economics.provenance_index(data["provenance"])
    catalog = economics.commodities()
    commodity_catalog = economics.commodity_catalog()
    quote_units = {row["id"]: row["units"] for row in commodity_catalog}
    comp = data["comparison"]
    errors = []
    if len(prov) != len(data["provenance"]):
        errors.append("系谱路径重复")
    if not validation.get("structure", True) or not validation.get("calculated", True):
        errors.append("原始模型校验未通过")
    if comp.get("issues") or any(c["status"] != "pass" for c in comp["checks"]):
        errors.append("论文经济核对存在冲突")
    # 特定已审定案例可启用有证据依据的适配例外；其他论文按通用规则处理。
    mode = identify(data, validation)
    screening = mode == "screening"
    legacy = legacy_scores(case)
    notes = list(NOTES.get(mode, []))
    if scenario:
        notes.append(f"用户情景 · {scenario['name']}。{scenario['basis']}")
        if scenario.get("aggregates"):
            notes.append("汇总费用已由用户调减。" if scenario["overlap"] == "split"
                         else "用户假设新增投入未计入原汇总费用，按额外支出试算。")
    gaps = validation.get("gaps", [])
    general = not mode and not legacy
    # 项目路线必须与经济证据路线一一对应，不能按数组位置猜测路线身份。
    plants = project["plants"]
    parameter_routes = data["parameters"]["routes"]
    if not plants or len(plants) != len(parameter_routes):
        raise ValueError("主产品或路线缺失，项目与证据必须逐条对应")
    parameters_by_name = {route["name"]: route for route in parameter_routes}
    if len(parameters_by_name) != len(parameter_routes):
        raise ValueError("经济证据中的路线名称重复")
    if {plant["name"] for plant in plants} != parameters_by_name.keys():
        raise ValueError("项目路线与经济证据路线名称不匹配")
    pub = publication(case, data["parameters"])
    trials = validation.get("base_trials", [])
    trials_by_name = {trial.get("name"): trial for trial in trials if trial.get("name")}
    routes = []
    for i, e in enumerate(plants):
        r = parameters_by_name[e["name"]]
        trial = trials_by_name.get(e["name"])
        p = e["plant"]
        route = uq.ROUTES[i] if legacy else f"R{i+1:02}"

        # 把路线级硬错误累计起来，以便一次预检返回完整错误清单。
        def stop(msg):
            errors.append(route + " · " + msg)

        if not p.get("plant_products") or p.get("plant_utilization", 0) <= 0:
            raise ValueError("主产品或有效利用率缺失")
        # 用 OpenPyTEA 重新构造路线并计算原始基准，用于后续一致性核验。
        year_info = normalize_years(
            r, e, i, prov, pub, mode, stop, project["project"].get("description", "")
        )
        base_info = year_info["base"]
        proxy_items = [
            v
            for v in [
                base_info,
                year_info["operating"],
                *year_info["equipment"],
                *year_info["prices"].values(),
            ]
            if v["is_proxy"] and v["effective_year"]
        ]
        if proxy_items:
            notes.append(f"{route} · 缺失或暂定的基年采用发表年 {pub['year']} 的前一年 {pub['year']-1} 代理，需复核。")
        if any(
            eq.get("cost_year") is not None
            and eq.get("cost_year") not in CEPCI
            or eq.get("target_year", 2024) not in CEPCI
            for eq in e["equipment"]
        ):
            stop("设备原始试算年份缺少 CEPCI，无法复核快照")
            continue
        product = next(iter(p["plant_products"]))
        if (
            not math.isfinite(p["plant_products"][product]["production"])
            or p["plant_products"][product]["production"] <= 0
        ):
            stop("主产品产量无效")
            continue
        obj = plant(e)
        base = float(obj.calculate_levelized_cost())
        product = obj.main_product
        try:
            per_tonne = units_per_tonne(product)
        except ValueError as exc:
            stop(str(exc))
            continue
        daily = p["plant_products"][product]["production"]
        daily_kg = daily_product_kg(p)
        days = operating_days(p["plant_utilization"])
        if not math.isfinite(base) or not math.isfinite(daily * days) or daily * days <= 0:
            stop("产量或原始 LCOP 无效")
        loc = float(obj._resolve_loc_factor())
        if not math.isfinite(loc) or loc <= 0:
            stop("区位系数无效")
        if loc != 1 and not screening:
            notes.append(f"原区位系数 {loc:g}，目标取 1。投资总额按原区位系数归一，分项同步调整。")
        year, currency = base_info["effective_year"], p["currency"]
        if year and currency != "USD" and (currency, year) not in FX:
            stop("缺少源年汇率")
        if currency != r["currency"] or r["factor"] != 1 or p.get("exchange_rate", 1) != 1:
            stop("需复核币种、汇率或经济换算系数")
        if any(t.get("purchased_cost") is None for t in e["equipment"]) or "rate" not in p.get(
            "operator_hourly_rate", {}
        ):
            stop("缺少显式设备价或人工费率")
        # 按路线索引论文中的经济核对指标，并检查当前引擎结果是否仍与已验收快照一致。
        checks = {c["metric"]: c for c in comp["checks"] if c["route"] == e["name"]}
        weak = (
            not ({"fixed_capital", "total_capital", "fixed_opex", "variable_opex"} & checks.keys())
            and not mode
        )
        if not trials and (weak or comp["status"] == "needs_review"):
            stop("缺少可核验的模型快照")
        for metric, val in dict(
            annual_output=(
                daily_kg if trial and trial.get("annual_output_unit") == "kg/year" else daily
            )
            * days,
            fixed_capital=obj.fixed_capital,
            total_capital=obj.fixed_capital + obj.working_capital,
            variable_opex=obj.variable_production_costs,
            fixed_opex=obj.fixed_production_costs,
            isbl=obj.isbl,
        ).items():
            if (
                trial is not None
                and metric in trial.get("economics", {})
                and not math.isclose(trial["economics"][metric], val, rel_tol=1e-7)
            ):
                stop("引擎基准与验证快照不一致 " + metric)
            if metric in checks and not math.isclose(
                float(checks[metric]["actual"]),
                val,
                rel_tol=1e-7,
            ):
                stop("经济核对值已过期 " + metric)
        if trials and (
            trial is None
            or not math.isclose(base, trial["lcop"], rel_tol=1e-8)
            or trial["product"] != product
        ):
            stop("基准 LCOP 或主产品与校验文件不一致")
        # 原始经济证据中的投入按字段名索引，以便与 OpenPyTEA 的变量费用字段配对。
        raw = {v["key"]: v for v in r["inputs"]}
        if len(raw) != len(r["inputs"]) or raw.keys() - p["variable_opex_inputs"].keys():
            stop("投入项重复或缺少引擎映射")
        items = []
        power = 0
        prefix = f"plants[{i}].plant."
        # 处理变动投入和副产品收入。主产品售价不属于 LCOP 成本项，因此跳过。
        for field in (
            "variable_opex_inputs",
            "plant_products",
        ):
            for key, v in p[field].items():
                if key == product and field == "plant_products":
                    continue
                path = prefix + field + "." + key
                price_mode = (scenario.get("modes", {}).get(str(i), {}).get(key)
                              if field == "variable_opex_inputs" else None)
                # 查找该字段的系谱依据，并在存在原始量价记录时核对数量和价格。
                source_daily = None
                conversion_audit = {}
                if field == "variable_opex_inputs" and key in raw:
                    try:
                        source_daily = check_raw(
                            raw[key],
                            v,
                            key.rsplit("_", 1)[-1],
                            daily_kg,
                            days,
                            audit=conversion_audit,
                        )
                    except ValueError as ex:
                        stop(key + " " + str(ex))
                # Scenario entries have their own exact record. Group/wildcard values
                # belong to the paper version and are not evidence for a new quote.
                info = economics.evidence(
                    {path: prov[path]} if price_mode and path in prov else prov,
                    path,
                    v,
                    stop,
                    source_values=raw.get(key) if field == "variable_opex_inputs" else None,
                    source_daily=source_daily,
                )
                if conversion_audit:
                    info["unit_conversion"] = conversion_audit
                    for row in info.get("source_daily_conversions", []):
                        row["unit"] = conversion_audit["source_unit"]
                if info.get("source_daily_conversions"):
                    notes.append(f"{route} · {key} 推导系谱保留原单位日量，已按原文与产量核对换算。")
                if screening:
                    parent = prov[f"plants[{i}]"]
                    bucket = (
                        "inputs_per_operating_day"
                        if field == "variable_opex_inputs"
                        else "products_per_operating_day"
                    )
                    if parent["value"][bucket][key] != v:
                        stop(key + " 路线系谱不一致")
                    info.update(status="numeric", paths=[parent["path"]], basis=parent["basis"])
                if (screening and field == "plant_products" and v["price"] == 0) or (
                    mode == "mixed_year" and key == "CO2_allowance_kg"
                ):
                    continue
                # 先按名称、单位和证据语境确定经济类型及可能对应的经济库商品。
                retained_credit = (field == "plant_products" and scenario.get("retain_credit")
                                   and any(c["route"] == i and c["key"] == key and
                                           c["price"] == v["price"] and c["production"] == v["production"]
                                           for c in scenario.get("credits", [])))
                if retained_credit and key.rsplit("_", 1)[-1] in economics.UNITS:
                    kind, unit, commodity, semantics = "credit", key.rsplit("_", 1)[-1], None, "policy_credit"
                    notes.append(f"{route} · {key} 按用户确认保留原政策收入，按原运营价格口径迁移。")
                else:
                    kind, unit, commodity, semantics = economics.classify(
                        key, field, v, currency, info, catalog, stop
                    )
                mapping_advice = None
                unit_conversion_proxy = None
                # 映射快照仅在单位、证据依据及商品目录仍匹配时复用。
                frozen = frozen_mappings.get((e["name"], key))
                if frozen and (
                    semantics == "thermal_energy"
                    and frozen.get("commodity") == "electricity"
                    or (commodity == "electricity" or semantics == "electricity_candidate")
                    and frozen.get("commodity") != "electricity"
                    or frozen.get("unit") != unit
                    or frozen.get("basis") != info.get("basis", "")
                    or frozen.get("commodity") not in (None, *catalog)
                ):
                    frozen = None
                if price_mode == "fixed":
                    commodity = None
                    notes.append(f"{route} · {key} 使用用户固定价，仅按目标年换汇，不套用地区报价或价格指数。")
                elif frozen:
                    commodity = frozen["commodity"]
                    mapping_advice = frozen.get("mapping_advice")
                    unit_conversion_proxy = frozen.get("unit_conversion_proxy")
                # 已知商品也可能在不同地区按质量和能量分别报价。只请求物性，不更改商品。
                elif (
                    kind == "input"
                    and commodity
                    and any(
                        not compatible(source, unit) for source in quote_units.get(commodity, [])
                    )
                ):
                    try:
                        mapping_advice = auto_mapping.recommend(
                            key,
                            unit,
                            info.get("basis", ""),
                            commodity_catalog,
                            required_commodity=commodity,
                        )
                    except RuntimeError:
                        notes.append(key + " 物性代理暂不可用，仅使用兼容报价。")
                # 只给实物投入匹配商品。未拆分金额没有可换算的物理量，不能套用商品单价。
                elif (
                    kind == "input"
                    and commodity is None
                    and semantics
                    not in (
                        "thermal_energy",
                        "unmapped_energy",
                    )
                ):
                    required_commodity = (
                        "electricity"
                        if economics.electricity_intent(key, info.get("basis", ""))
                        else None
                    )
                    mapping_failed = False
                    try:
                        mapping_advice = auto_mapping.recommend(
                            key,
                            unit,
                            info.get("basis", ""),
                            commodity_catalog,
                            required_commodity=required_commodity,
                        )
                    except RuntimeError:
                        mapping_failed = True
                        if required_commodity:
                            stop(key + " 必须匹配 " + required_commodity + " 情景价格，但 API 映射暂不可用")
                        else:
                            notes.append(key + " 商品映射 API 暂不可用，已回退到论文价格迁移。")
                    if required_commodity and mapping_advice is None and not mapping_failed:
                        stop(key + " 必须匹配 " + required_commodity + " 情景价格，未得到有效 API 映射")
                    if (
                        semantics == "fuel_energy"
                        and mapping_advice
                        and mapping_advice["commodity_id"] not in (None, "natural_gas")
                    ):
                        notes.append(key + " API 建议商品与燃料语义不一致，已回退论文价格迁移。")
                        mapping_advice = None
                    if mapping_advice and mapping_advice["commodity_id"]:
                        commodity = mapping_advice["commodity_id"]
                        if not economics.ALIASES.get(key.lower()) and unit == "kWh":
                            semantics = (
                                "fuel_energy"
                                if commodity == "natural_gas"
                                else "physical_input"
                                if commodity == "electricity"
                                else "dedicated_power"
                            )
                        notes.append(f"{key} 由商品映射 API 自动匹配为 {commodity}。")
                    elif mapping_advice:
                        notes.append(f"{key} 未找到适用的本地经济商品，保留论文价格。")
                # 供热或用途不明的能耗不应误套工业电价，记录说明并沿用论文价格迁移。
                if semantics == "thermal_energy":
                    notes.append(key + " 已识别为未分级供热，沿用论文价格迁移，不映射为工业电力。")
                elif semantics == "unmapped_energy":
                    notes.append(key + " 能源用途未确认，沿用论文价格迁移，不套用地区电价。")
                # Quantity evidence belongs in the audit, not in the shared price draw ID.
                src = (
                    raw.get(key, {}).get("price_source")
                    or prov.get(path + ".price", {}).get("basis")
                    or info["basis"]
                )
                # 年度金额按每日分摊时，年化后应恰好对应一笔年度费用。
                if semantics == "annual_amount" and not math.isclose(v["consumption"] * days, 1):
                    stop(key + " 年费分摊不等于一年")
                if semantics == "specific_cost" and not math.isclose(v["consumption"], daily_kg):
                    stop(key + " 费用基准与主产品产量不符")
                quantity = v.get("consumption", v.get("production"))
                if not math.isfinite(quantity) or quantity < 0:
                    stop(key + " 数量无效")
                price = v["price"]
                if price < 0 or not math.isfinite(price):
                    stop(key + " 单价无效")
                if price == 0 and price_mode != "fixed":
                    if "price" not in info["numeric"] and key not in raw:
                        stop(key + " 零价格缺少原文或结构化依据")
                    notes.append(key + " 原模型为零价。地区模型优先匹配库价，缺价保留零值，不对零值拟合对数正态。")
                if general and info["status"] == "project_only" and key not in raw:
                    weak = True
                    notes.append(key + " 仅有项目记录，缺少独立价格系谱。")
                # 电力年用量用于判定目标地区对应的用电负荷档位。
                if (
                    field == "variable_opex_inputs"
                    and kind != "input"
                    and economics.electricity_intent(key)
                ):
                    stop(key + " 仅有电力费用，缺少可核验的购电量，无法匹配情景电价")
                if commodity == "electricity" and not compatible(unit, "MWh"):
                    stop(key + " 电力必须采用能量单位，无法确定年购电量")
                elif commodity == "electricity":
                    power += quantity * days * scale(unit, "MWh")
                if semantics in ("dedicated_power", "capture_service"):
                    notes.append("专用电源和厂内捕集服务沿用论文成本迁移，不套用工业电价或外购气价。")
                if kind == "credit" and general:
                    notes.append("副产品按原销售边界和论文价格指数迁移，未用采购报价替代销售净价。")
                it = record(
                    route,
                    key,
                    kind,
                    price,
                    currency,
                    unit,
                    src,
                    legacy,
                    path=path,
                    quantity=quantity,
                    annual_quantity=quantity * days,
                    economic_type=semantics,
                    evidence=info,
                )
                it["commodity"] = commodity
                if price_mode:
                    it["price_mode"] = price_mode
                if unit_conversion_proxy:
                    it["unit_conversion_proxy"] = unit_conversion_proxy
                if mapping_advice:
                    it["mapping_advice"] = {
                        "provider": "responses_api",
                        "model": auto_mapping.model_name(),
                        "commodity_id": mapping_advice["commodity_id"],
                        "confidence": mapping_advice["confidence"],
                        "reason": mapping_advice["reason"],
                    }
                    if mapping_advice.get("conversion_proxy"):
                        it["unit_conversion_proxy"] = mapping_advice["conversion_proxy"]
                if general and kind == "input" and key not in raw and info["status"] != "numeric":
                    it.update(
                        matrix="PM-06",
                        scores=dict(R=4, C=4, S=3, B=4),
                        reason="取提取模型数值，缺独立量价核验，使用推导先验。",
                    )
                items.append(it)
        # 追加资本按发生年份进入现金流，金额与年份必须一一对应且处于项目寿命内。
        extra = p.get("additional_capex_cost") or {}
        years = p.get("additional_capex_years") or {}
        if extra:
            if (
                not isinstance(extra, dict)
                or not isinstance(years, dict)
                or set(extra) != set(years)
            ):
                stop("追加投资金额与发生期需一一对应")
            else:
                for name, amount in extra.items():
                    if (
                        not 1 <= years[name] <= p["project_lifetime"]
                        or not math.isfinite(amount)
                        or amount < 0
                    ):
                        stop("追加投资金额或年份无效")
                    key = "additional_capex/" + name
                    it = record(
                        route,
                        key,
                        "additional_capex",
                        amount,
                        currency,
                        "",
                        prov.get(prefix + "additional_capex_cost", {}).get("basis", "引擎分期投资"),
                        legacy,
                        period=years[name],
                    )
                    it.update(
                        matrix="PM-07", scores=dict(R=3, C=3, S=3, B=4), reason="投产前追加资本，按发生期折现。"
                    )
                    items.append(it)
                notes.append("追加投资按原发生期折现，单独抽样，不重复并入固定资本。")
        # 将引擎汇总资本和固定运营费作为地区迁移项加入参数清单。
        for key, val, unit in [
            ("fixed_capital", obj.fixed_capital, ""),
            (
                "fixed_opex",
                obj.fixed_production_costs,
                "year",
            ),
        ]:
            if val <= 0:
                stop("缺少 " + key)
            items.append(
                record(
                    route,
                    key,
                    key,
                    val,
                    currency,
                    unit,
                    checks.get(key, checks.get("total_capital", {})).get("source", "引擎汇总"),
                    legacy,
                )
            )
        if len({v["key"] for v in items}) != len(items):
            stop("成本与收益标识重复")
        # 为参数记录补充适用案例先验，并标明后续采用的迁移方法。
        apply_priors(mode, items)
        for it in items:
            default = (
                base_info
                if it["kind"] in ("fixed_capital", "additional_capex")
                else year_info["operating"]
            )
            if it["key"] in year_info["prices"]:
                it["year_info"] = year_info["prices"][it["key"]]
            else:
                it["year_info"] = dict(default, inherited=True)
            it["migration_method"] = (
                "fixed" if it.get("price_mode") == "fixed" else
                "capital_index"
                if it["kind"] in ("fixed_capital", "additional_capex")
                else "linked_cost"
                if it["kind"] == "fixed_opex"
                else "annual_ratio"
                if it.get("reference_eur_kg")
                else "database_priority"
                if it["commodity"]
                else "paper_index"
            )
        overhead = prov.get(
            prefix + "fixed_opex_components.general_plant_overhead",
            prov.get("plants[*].plant.fixed_opex_components.general_plant_overhead", {}),
        )
        linked_overhead = bool(re.search(r"FDC.*CAPEX|CAPEX.*FDC", overhead.get("basis", ""), re.I))
        # 汇总路线级财务、边界、年产量、用电量、负荷档及经济参数。
        routes.append(
            dict(
                id=route,
                name=e["name"],
                product=product,
                base=base * per_tonne,
                currency=currency,
                year=year,
                reported_year=r.get("cost_year"),
                year_info=year_info,
                has_year_proxy=bool(proxy_items),
                operating_year=year_info["operating"]["effective_year"],
                mode=mode,
                verified=list(checks),
                weak_evidence=bool(weak),
                linked_overhead=linked_overhead,
                source_location=loc,
                annual_t=daily_kg * days * scale("kg", "t"),
                power_mwh=power,
                band=BANDS[
                    bisect_right(
                        [
                            20,
                            500,
                            2000,
                            20000,
                            70000,
                            150000,
                        ],
                        power,
                    )
                ],
                boundary=r["boundary"],
                finance={
                    k: p.get(k)
                    for k in (
                        "interest_rate",
                        "project_lifetime",
                        "working_capital",
                        "capex_ramp",
                        "production_ramp",
                        "fixed_opex_ramp",
                        "variable_opex_ramp",
                    )
                },
                items=items,
            )
        )
    if any(r["has_year_proxy"] for r in routes):
        notes.append("代理年份按前后两年内可用 CPI-U 或 CEPCI 的对数比标准差估算，计入 E3/E4。同篇共享扰动，地区库价不再叠加。")
    if not routes:
        errors.append("没有可计算路线")
    if routes and not any(it["commodity"] for r in routes for it in r["items"]):
        notes.append("无可直接替换的当地报价。各地区共享同一组迁移估算，不支持据此选址。")
    # 最终等级和可比性由错误、证据完整性、路线边界及经济核对状态共同决定。
    grade, comparable = economics.tier(routes, comp, gaps, mode, legacy, errors)
    if grade == "C":
        notes.append("仅显示已建模成本，主要费用未独立核验。缺失项未计入不确定性区间，不提供排名或胜率。")
    if grade == "B":
        notes.append("条件估算。请结合缺口及迁移依据解读成本区间。")
    if len(routes) > 1 and not comparable:
        notes.append("路线边界或数据覆盖尚未确认可比，分路线展示。")
    return project, dict(
        paper=case.name,
        publication=pub,
        normalization_version=NORMALIZATION_VERSION,
        name=project["project"]["name"],
        routes=routes,
        legacy=bool(legacy),
        mode=mode,
        notes=list(dict.fromkeys(notes)),
        grade=grade,
        comparable=comparable,
        status=comp["status"],
        gaps=validation.get("gaps", []),
        errors=list(dict.fromkeys(errors)),
        ready=not errors,
        assessment="D01 已核验缓存" if legacy else "本地系谱工程先验，待复核",
        hashes=input_hashes,
    )


def mapping_snapshot(profile):
    """冻结预检时的商品映射决定，供该批次正式计算复用。"""
    mappings = []
    for route in profile.get("routes", []):
        for item in route.get("items", []):
            if not (
                item.get("kind") == "input"
                or item.get("economic_type") == "annual_amount"
                or item.get("commodity")
            ):
                continue
            # 只保存会影响价格适配的投入、年度金额和已映射商品，并保留证据口径。
            mappings.append(
                {
                    "route_name": route["name"],
                    "key": item["key"],
                    "unit": item.get("target_unit"),
                    "basis": (item.get("evidence") or {}).get("basis", ""),
                    "commodity": item.get("commodity"),
                    "mapping_advice": item.get("mapping_advice"),
                    "unit_conversion_proxy": item.get("unit_conversion_proxy"),
                }
            )
    return {"version": 2, "input_hashes": profile.get("hashes", {}), "mappings": mappings}
