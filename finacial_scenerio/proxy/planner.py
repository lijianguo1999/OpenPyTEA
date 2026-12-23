"""One independent calibration and material balance per catalog year."""
from math import exp, log, sqrt
from statistics import median, mean
from .advisor import YEARS, advice

BANDS = ("IF", "IE", "ID", "IC")
CNY = {
    2021: 6.44897518024316,
    2022: 6.73715811237118,
    2023: 7.0839984234363,
    2024: 7.19749110789916,
}
FX = "https://api.worldbank.org/v2/country/CHN/indicator/PA.NUS.FCRF?date=2021:2024&format=json"


def diagnostics(errors):
    return dict(
        n=len(errors),
        log_bias=mean(errors),
        rmse_log=sqrt(mean(e**2 for e in errors)),
        mdape=median(abs(exp(-e) - 1) for e in errors),
    )


def jackknife(estimates):
    center = mean(estimates)
    return sqrt((1 - 1 / len(estimates)) * sum((x - center) ** 2 for x in estimates))


def band_fit(quotes, band, target="IG"):
    # target / band. Fit the log ratio on training regions only for each holdout.
    pairs = {
        r: log(q[target].value / q[band].value)
        for r, q in quotes.items()
        if target in q and band in q
    }
    if len(pairs) < 5:
        raise ValueError("Too few paired electricity tariffs")
    errors = {
        r: v - mean(w for k, w in pairs.items() if k != r) for r, v in pairs.items()
    }
    return dict(
        factor=exp(mean(pairs.values())),
        estimator_se=jackknife([pairs[r] - v for r, v in errors.items()]),
        raw_mdape=diagnostics(pairs.values())["mdape"],
        errors=errors,
        **diagnostics(errors.values()),
    )


def pool_fit(pool):
    if len(pool) < 5 or len({(q.currency, q.unit) for q in pool.values()}) != 1:
        raise ValueError("Insufficient or incompatible quotes")
    errors = {
        r: log(q.value / median(v.value for k, v in pool.items() if k != r))
        for r, q in pool.items()
    }
    # A conservative regional spread benchmark, not a validation of model-selected pairs.
    pairwise = [
        log(q.value / v.value) for r, q in pool.items() for k, v in pool.items() if k != r
    ]
    return dict(
        median=dict(
            errors=errors,
            estimator_se=jackknife([log(pool[r].value) - v for r, v in errors.items()]),
            **diagnostics(errors.values()),
        ),
        donor=diagnostics(pairwise),
        prices={r: [q.price_id, q.value] for r, q in pool.items()},
    )


def cross(item, r, year, pool, fit, decision):
    if year not in decision["years"]:
        raise ValueError("Advice outside year range")
    method = decision["method"]
    scores = {k: decision[k] for k in ("G", "S")}
    if method == "paper":
        return dict(method=method, advice=decision, scores=scores, reason="采用论文迁移价")
    if method == "median":
        ordered = sorted(pool.values(), key=lambda q: (q.value, q.price_id))
        middle = ordered[(len(ordered) - 1) // 2 : len(ordered) // 2 + 1]
        q = max(middle, key=lambda x: x.uncertainty["log_sigma"])
        factor = mean(v.value for v in middle) / q.value
        ids = [v.price_id for v in middle]
        reason = f"同年 {len(pool)} 个地区中位价，UQ 参考{q.details['region']}"
    else:
        q = pool[decision["donor"]]
        ids = [q.price_id]
        factor = 1.0
        reason = f"同年{q.details['region']}代理"
    return dict(
        method=method,
        source=q.details["region_id"],
        source_ids=ids,
        advice=decision,
        factor=factor,
        reason=reason,
        scores=scores,
        axis="G",
        calibration={k: v for k, v in fit[method].items() if k != "errors"},
    )


def plan(db, year, choose_power, subregions, combined):
    if year not in YEARS:
        raise ValueError(year)
    catalog = dict(
        db.db.execute(
            "SELECT region_id,name FROM scenarios JOIN regions USING(region_id) WHERE year=? ORDER BY region_id",
            (year,),
        )
    )
    decisions = {
        k: v for group in ("CN", "EU", "materials") for k, v in advice(db, group).items()
    }
    power = {r: db.get_scenario(r, year, "electricity") for r in catalog}
    cn = {r: choose_power(r, q) for r, q in power.items() if r.startswith("CN-")}
    eu = {
        r: {v.details["variant"]: v for v in q}
        for r, q in power.items()
        if r.startswith("EU-")
    }
    pools = {
        "CN/electricity": {
            r: q for r, q in cn.items() if q and r not in subregions | combined.keys()
        },
        "EU/electricity": {r: q["IG"] for r, q in eu.items() if "IG" in q},
    }
    for item in ("carbon_dioxide", "activated_carbon"):
        pools["EU/" + item] = {
            r: db.get_price(r, year, item) for r in eu if db.get_scenario(r, year, item)
        }
    fits = {k: pool_fit(v) for k, v in pools.items()}
    bands = {b: band_fit(eu, b) for b in BANDS}
    jobs = []
    for r, name in catalog.items():
        local = r in cn
        opts = dict(
            name=name,
            country="China" if local else name,
            commodities={
                "co2_kg": "carbon_dioxide_liquid" if local else "carbon_dioxide"
            },
            fx_source=FX if local else "scenarios.usd_per_eur",
            proxies={},
        )
        if local:
            opts["cny_per_usd"] = CNY[year]
        notes = []
        exploratory = False

        def missing(item):
            key = r[:2] + "/" + item
            rule = cross(item, r, year, pools[key], fits[key], decisions[item + "/" + r])
            opts["proxies"][item] = rule
            return rule

        q = (
            cn[r]
            if local
            else next((eu[r][b] for b in ("IG", *BANDS) if b in eu[r]), None)
        )
        if q is None:
            rule = missing("electricity")
            q = pools[r[:2] + "/electricity"][rule["source"]]
            notes.append("电价" + rule["reason"])
            exploratory = True
        elif local and (r in subregions or r in combined):
            scores = {}
            if r in subregions:
                scores["G"] = 4
                notes.append("省内局部电价")
            if r in combined:
                scores["S"] = 2
                notes.append("组合电压含 110 kV")
            opts["power_proxy"] = dict(scores=scores, reason="，".join(notes))
        elif not local and "IG" not in eu[r]:
            band = q.details["variant"]
            fit = bands[band]
            reason = f"当地 {band} 按同年配对价格比修正至 IG"
            opts["proxies"]["electricity"] = dict(
                method="band",
                source=r,
                source_ids=[q.price_id],
                factor=fit["factor"],
                reason=reason,
                scores={"S": min(5, 3 + BANDS.index(band))},
                axis="S",
                calibration={k: v for k, v in fit.items() if k != "errors"},
            )
            notes.append(reason)
            exploratory = band in ("IC", "ID")
        opts.update(tariff=q.details["variant"], power_region=q.details["region_id"])
        for item, label in (
            (opts["commodities"]["co2_kg"], "CO₂"),
            ("activated_carbon", "活性炭"),
        ):
            if not db.get_scenario(r, year, item):
                rule = missing(item)
                notes.append(label + rule["reason"])
                exploratory |= item == "activated_carbon"
        jobs.append(
            dict(
                id=r,
                name=name,
                settings=opts,
                status="exploratory" if exploratory else "proxy" if notes else "primary",
                reason="。".join(notes) or "本地目标电价，CO₂ 与活性炭使用库内规格代理",
            )
        )
    return jobs, dict(bands=bands, pools=fits)
