"""Marginal distributions from transparent pedigree scores and proxy residuals."""
from math import log, exp, sqrt, expm1, isfinite
from statistics import NormalDist

DIMS = "RCTGSB"
Z = NormalDist().inv_cdf(0.95)


def pedigree(p, matrix):
    kind = p["source_type"]
    group = next(m for m, v in matrix.items() if kind in v)
    scores = dict(zip(DIMS, matrix[group][kind], strict=True))
    d = p["raw"]
    year = p["year"]
    model = None

    def age(base):
        gap = abs(base - year)
        return 1 if not gap else 2 if gap == 1 else 3 if gap <= 3 else 4 if gap <= 5 else 5

    if group == "PM-01":
        n = d["锚点供应商数"]
        scores.update(
            C=1 if n >= 10 else 2 if n >= 5 else 3 if n >= 2 else 4,
            T=age(int(str(d["锚点抓取时间"])[:4])),
            S=2 if d["锚点规格数"] == 1 else 4,
        )
        if kind == "national":
            model = "province/" + p["commodity_id"]
        evidence = f"{d['锚点类型']}，供应商 {n}，规格 {d['锚点规格数']}，采集于 {str(d['锚点抓取时间'])[:4]} 年"
    elif kind == "cn_power":
        cov = d["2024覆盖率"]
        scores.update(
            C=1
            if cov == 1
            else 2
            if cov >= 0.9
            else 3
            if cov >= 0.75
            else 4
            if cov >= 0.5
            else 5,
            T=age(2024),
        )
        if cov < 1:
            model = "months/" + d["2024缺失月份"]
        evidence = f"2024 年覆盖 {cov:.1%}，{d['价格性质']}"
    elif kind == "index":
        ref = d["指数依据"]
        level = ref["匹配层级"]
        scores.update(T=age(ref["基准年"]), G=4 if "区域代理" in level else 1)
        if level == "同国较宽分类":
            scores["S"] = 5
        evidence = f"{ref['基准年']} 年基准，{ref['指数地区']}，{level}"
    elif kind == "eu_power":
        flags = [d.get(f"H{i}原始标识") for i in [1, 2]]
        if any(flags):
            scores["R"] = 2
        evidence = f"{d['税费口径']}，{d['年价状态']}，原始标识 {flags}"
    else:
        evidence = d.get("数据类型", d.get("H2_CO2接入方式")) + " " + p["variant"]
    return group, scores, evidence, model


def factor_id(p, axis):
    kind = p["source_type"]
    item = p["commodity_id"]
    region = p["region_id"]
    d = p["raw"]
    if kind in ("provincial", "national"):
        if axis == "T":
            return f"ppi/{region}/{p['year']}"
        if axis == "G":
            return f"local/{item}/{region}"
        return f"anchor/{item}/{'CN' if kind=='national' else region}/{axis}"
    if kind == "cn_power":
        if axis == "T":
            return f"power-ppi/{p['year']}"
        return f"tariff/{region}/{p['variant']}/{axis}"
    if kind == "index":
        ref = d["指数依据"]
        if axis == "T":
            return f"index/{ref['指数地区']}/{ref['指数CPA类别']}/{ref['基准年']}/{p['year']}"
        if axis == "R":
            return f"trade/{region}/{item}/{ref['基准年']}"
    if kind == "imports" and axis == "R":
        return f"trade/{region}/{item}/{p['year']}"
    return p["price_id"] + "/" + axis


def summarize(value, statistic, sigma):
    if statistic not in ("mean", "median") or value <= 0 or sigma <= 0 or not isfinite(sigma):
        raise ValueError((value, statistic, sigma))
    mu = log(value) - (sigma**2 / 2 if statistic == "mean" else 0)
    mean = exp(mu + sigma**2 / 2)
    cv = sqrt(expm1(sigma**2))
    return dict(
        mean=mean,
        median=exp(mu),
        std=cv * mean,
        cv=cv,
        log_mu=mu,
        log_sigma=sigma,
        gsd=exp(sigma),
        p05=exp(mu - Z * sigma),
        p50=exp(mu),
        p95=exp(mu + Z * sigma),
    )


def evaluate(p, cfg, models):
    group, scores, reason, key = pedigree(p, cfg["pedigree_matrix"])
    rules = cfg["distribution_rules"]
    mode = rules["mode"]
    statistic = rules["statistics"][p["source_type"]]
    parts = []
    replaced = ""
    if mode != "prior" and key and models.get(key, {}).get("used"):
        # Provincial LOO includes differences in local supplier and grade composition.
        replaced = "CGS" if key.startswith("province/") else "C"
        parts.append(
            (
                replaced,
                models[key]["rmse_log"],
                key,
                factor_id(p, "G" if "G" in replaced else "C"),
            )
        )
    for dim, score in scores.items():
        if score is None or dim in replaced:
            continue
        if not 1 <= score <= 5:
            raise ValueError((dim, score))
        gsd = cfg["pedigree_factors"][dim][score - 1]
        if gsd < 1 or not isfinite(gsd):
            raise ValueError(gsd)
        if gsd > 1:
            parts.append((dim, log(gsd), "prior", factor_id(p, dim)))
    unknown = "".join(k for k, v in scores.items() if v is None)
    sigma = sqrt(sum(t[1] ** 2 for t in parts))
    prior = any(t[2] == "prior" for t in parts)
    status = "prior" if not replaced else "hybrid" if prior else "calibrated"
    if not sigma or p["value"] <= 0 or (mode == "calibrated" and (prior or unknown)):
        status = "unquantified"
        dist = None
        values = {}
    else:
        dist = "lognormal"
        values = summarize(p["value"], statistic, sigma)
    return (
        (group, *scores.values(), unknown, reason),
        parts,
        (
            statistic,
            dist,
            status,
            *(
                values.get(k)
                for k in "mean median std cv log_mu log_sigma gsd p05 p50 p95".split()
            ),
        ),
    )
