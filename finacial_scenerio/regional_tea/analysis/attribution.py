"""Exact variance Shapley effects of signed sums of products of shared lognormal factors."""
from collections import defaultdict
from itertools import combinations
from math import exp, expm1, prod
import numpy as np
from ..engine import Draws, EXPERIMENTS, cashflow


def ownership(records):
    uses = defaultdict(set)
    for m in records:
        for z in m["parts"] + m.get("linked_year_parts", []):
            uses[identity(z)].add(m["key"])
    return {k: (next(iter(v)) if len(v) == 1 else "shared") for k, v in uses.items()}


def identity(z):
    return z["group"], z["id"], z.get("scope")


def terms(entry, params, cost):
    rows = {p["key"]: p for p in params}
    fixed = rows["fixed_opex"]
    fc = rows["fixed_capital"]
    other = [z for z in fixed["parts"] if z["group"] == "paper"]
    for k, m in rows.items():
        if k == "fixed_opex":
            continue
        c = cost.get(k, 0) + (cost.get("working_capital", 0) if k == "fixed_capital" else 0)
        yield c, [m]
    if not fixed["value"]:
        return
    w = cost["fixed_opex"] / fixed["value"]
    if "variable_weights" in fixed:
        residual = dict(fixed, parts=other)
        linked_fc = fc
        if "linked_year_parts" in fixed:
            parts = [z for z in fc["parts"] if not z["id"].startswith("base-year/")]
            linked_fc = dict(fc, parts=parts + fixed["linked_year_parts"])
        yield w * fixed["linked"], [linked_fc, residual]
        yield w * fixed["constant"], [fixed]
        for key, weight in fixed["variable_weights"].items():
            yield w * weight * rows[key]["value"], [rows[key], residual]
    elif fixed.get("dynamic_markup"):
        # The native model's cost-based fees depend on sampled variable costs.
        p = entry["plant"]
        fees = sum(
            p["fixed_opex_factors"][k] for k in ("patents_royalties", "distribution_selling", "rnd")
        )
        markup = fees / (1 - fees)
        linked = fixed["value"]
        for key, v in p["variable_opex_inputs"].items():
            amount = v["consumption"] * v["price"] * p["plant_utilization"] * 365 * markup
            linked -= amount
            yield w * amount, [rows[key], fixed]
        yield w * linked, [fc, fixed]
    else:
        yield w * fixed["linked"], [fc, dict(fixed, parts=other)]
        yield w * (fixed["value"] - fixed["linked"]), [fixed]


def effects(vectors, owners):
    # Expand each pairwise covariance as prod(1 + expm1(group dot product)) - 1.
    # Each nonempty interaction belongs equally to its participants.
    out = defaultdict(float)
    for i, (a, u) in enumerate(vectors):
        for j, (b, v) in enumerate(vectors[: i + 1]):
            dots = defaultdict(float)
            for k, sigma in u.items():
                if k in v:
                    dots[owners[k]] += sigma * v[k]
            for n in range(1, len(dots) + 1):
                for subset in combinations(dots, n):
                    share = a * b * (1 if i == j else 2) * prod(expm1(dots[k]) for k in subset) / n
                    for k in subset:
                        out[k] += share
    total = sum(out.values())
    if total <= 0:
        return {}, 0
    return {k: v / total for k, v in out.items()}, total


def calculate(entry, records, cost, draws, y):
    # 历史数据中的独立 conversion_proxy 组未参与 E4，回放时也不能计入方差。
    if any(z["group"] == "conversion_proxy" for m in records for z in m["parts"]):
        records = [
            dict(m, parts=[z for z in m["parts"] if z["group"] != "conversion_proxy"])
            for m in records
        ]
    owner = ownership(records)
    vectors = []
    reconstructed = np.zeros_like(y)
    for coeff, items in terms(entry, records, cost):
        if not coeff:
            continue
        powers = defaultdict(float)
        shift = 0.0
        for item in items:
            for part in item["parts"]:
                powers[identity(part)] += part["sigma"]
                if item["statistic"] == "mean":
                    shift -= part["sigma"] ** 2 / 2
        mean = coeff * exp(shift + sum(s * s for s in powers.values()) / 2)
        vectors.append((mean, powers))
        reconstructed += coeff * prod(draws.multiplier(item, EXPERIMENTS["E4"]) for item in items)
    error = float(np.max(np.abs(reconstructed - y)))
    if any(c < 0 for c, _ in vectors) and np.allclose(
        np.maximum(0, reconstructed), y, rtol=1e-9, atol=1e-6
    ):
        return censored(
            vectors,
            owner,
            draws.seed,
            float(np.max(abs(np.maximum(0, reconstructed) - y))),
            float(np.mean(y == 0)),
        )
    if not np.allclose(reconstructed, y, rtol=1e-9, atol=1e-6):
        # 老包的论文抽样曾按地区生成。仅在新口径无法回放旧数据时尝试旧作用域。
        if "variable_weights" not in next(m for m in records if m["key"] == "fixed_opex") and any(
            z["group"] == "paper" and "scope" not in z for m in records for z in m["parts"]
        ):
            historical = [
                dict(
                    m,
                    parts=[
                        dict(z, scope=draws.region)
                        if z["group"] == "paper" and "scope" not in z
                        else z
                        for z in m["parts"]
                    ],
                )
                for m in records
            ]
            return calculate(entry, historical, cost, draws, y)
        return estimate(entry, records, owner, draws, y)
    shares, var = effects(vectors, {k: k[0] for k in owner})
    drivers, other = effects(vectors, owner)
    if not np.isclose(var, other, rtol=1e-10):
        raise ValueError("方差分解未闭合")
    return dict(
        shares=shares,
        drivers=drivers,
        attribution=dict(method="解析 Shapley" if var else "零方差", variance=var, replay_error=error),
    )


def estimate(entry, records, owner, draws, y):
    """Pick-freeze estimation for nonlinear cash flows. Reject stale or noisy results."""
    groups = EXPERIMENTS["E4"]

    def evaluate(g):
        return cashflow(entry, records, g.sample(records, groups))

    def unavailable(reason, **meta):
        return dict(shares={}, drivers={}, attribution=dict(method="未发布", reason=reason, **meta))

    if not np.allclose(evaluate(draws), y, rtol=1e-9, atol=1e-6):
        return unavailable("样本回放不一致")
    if not np.var(y):
        return unavailable("零方差")
    rng = np.random.default_rng(draws.seed)
    n = 512
    results = {}
    se = {}
    for kind, mapping in [("shares", {k: k[0] for k in owner}), ("drivers", owner)]:
        keys = sorted(set(mapping.values()))
        if not keys:
            return unavailable("缺少独立因子")
        runs = []
        for _ in range(12):
            a, b = [
                Draws(draws.region, draws.year, n, int(rng.integers(2**32))) for _ in range(2)
            ]
            va = evaluate(a)
            prev = evaluate(b)
            contrib = {}
            for key in rng.permutation(keys):
                for (group, uid, scope), k in mapping.items():
                    if key == k:
                        default = "paper" if group == "paper" else a.region
                        idx = (scope if scope is not None else default, group + "/" + uid)
                        b.cache[idx] = a.cache[idx]
                now = evaluate(b)
                contrib[key] = float(np.mean((va - va.mean()) * (now - prev)))
                prev = now
            runs.append([contrib[k] for k in keys])
        avg = np.mean(runs, axis=0)
        if sum(avg) <= 0:
            return unavailable("方差过小")
        errors = np.std(runs, axis=0, ddof=1) / np.sqrt(len(runs)) / sum(avg)
        se[kind] = dict(zip(keys, errors))
        results[kind] = dict(zip(keys, avg / sum(avg)))
    meta = dict(seed=draws.seed, n=n, repeats=12, standard_errors=se)
    if any(v > 0.03 for row in se.values() for v in row.values()) or any(
        v < 0 for r in results.values() for v in r.values()
    ):
        return unavailable("条件抽样估计未收敛", **meta)
    return dict(**results, attribution=dict(method="条件抽样 Shapley", **meta))


def censored(vectors, owner, seed, error, zero_fraction):
    """Shapley for max(LCOP,0). Couple differences that share a random predecessor set.
    Each permutation uses independent A,B. For driver j, half the expected
    product of the A-B contrasts at A and at a hybrid equals its marginal
    conditional variance. Resample entire groups, including shared factors.
    """
    ids = list(owner)
    sigma = np.array([[powers.get(k, 0.0) for k in ids] for _, powers in vectors])
    levels = np.array([m for m, _ in vectors]) * np.exp(-0.5 * np.sum(sigma * sigma, axis=1))
    rng = np.random.default_rng(seed)
    n = 1024
    meta = dict(
        seed=seed,
        n=n,
        repeats=16,
        replay_error=error,
        zero_fraction=zero_fraction,
        standard_errors={},
    )
    out = {}
    for kind, groups in [("shares", [k[0] for k in ids]), ("drivers", [owner[k] for k in ids])]:
        keys = sorted(set(groups))
        batches = []
        for _ in range(meta["repeats"]):
            a, b = rng.standard_normal((2, len(ids), n))
            aa = levels[:, None] * np.exp(sigma @ a)
            va = aa.sum(axis=0)
            row = {}
            order = rng.random((len(keys), n))
            # Independently permute groups for each draw.
            for j, key in enumerate(keys):
                ix = [i for i, k in enumerate(groups) if key == k]
                affected = np.flatnonzero(np.any(sigma[:, ix], axis=1))
                if not len(affected):
                    row[key] = 0.0
                    continue
                weights = sigma[affected]
                delta = weights[:, ix] @ (b[ix] - a[ix])
                contrast = np.maximum(va, 0) - np.maximum(
                    va + (aa[affected] * np.expm1(delta)).sum(axis=0), 0
                )
                use_b = order[[keys.index(k) for k in groups]] > order[j]
                ha = levels[affected, None] * np.exp(weights @ np.where(use_b, b, a))
                ha_sum = ha.sum(axis=0)
                # Unaffected terms also determine whether the floor binds.
                base = (levels[:, None] * np.exp(sigma @ np.where(use_b, b, a))).sum(axis=0)
                contrast2 = np.maximum(base, 0) - np.maximum(
                    base - ha_sum + (ha * np.exp(delta)).sum(axis=0), 0
                )
                row[key] = float(np.mean(contrast * contrast2) * 0.5)
            batches.append([row[k] for k in keys])
        avg = np.mean(batches, axis=0)
        if sum(avg) <= 0:
            return dict(shares={}, drivers={}, attribution=dict(method="未发布", reason="零方差", **meta))
        estimates = avg / sum(avg)
        se = (
            np.std(np.array(batches) - np.outer(np.sum(batches, axis=1), estimates), axis=0, ddof=1)
            / sum(avg)
            / np.sqrt(len(batches))
        )
        meta["standard_errors"][kind] = dict(zip(keys, se))
        out[kind] = dict(zip(keys, estimates))
    if any(v > 0.03 for r in meta["standard_errors"].values() for v in r.values()) or any(
        v < 0 for r in out.values() for v in r.values()
    ):
        return dict(
            shares={}, drivers={}, attribution=dict(method="未发布", reason="条件抽样估计未收敛", **meta)
        )
    return dict(**out, attribution=dict(method="条件抽样 Shapley", **meta))
