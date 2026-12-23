import numpy as np
from ..engine import EXPERIMENTS, compare, summary


def distribution(v, n):
    if v.shape != (n,) or not np.isfinite(v).all():
        raise ValueError("样本数量或取值无效")
    step = 25 * max(1, int(np.ceil(np.ptp(v) / 7500)))
    bins, counts = np.unique(np.floor(v / step), return_counts=True)
    return dict(
        **summary(v),
        step=step,
        cv=float(v.std() / abs(v.mean())) if v.mean() else None,
        bins=np.column_stack(((bins + 0.5) * step, counts)).tolist(),
        box=np.percentile(v, [0, 25, 50, 75, 100]).tolist(),
    )


def extract(reg, archive, n, paired):
    pairs = []
    winners = {}
    stats = {t["id"]: {} for t in reg["routes"]}
    e4 = None
    for e in EXPERIMENTS:
        arrays = {k: archive[e + "__" + k] for k in stats}
        if e == "E4":
            e4 = arrays
        for t in reg["routes"]:
            k = t["id"]
            s = distribution(arrays[k], n)
            for field, v in t["stats"][e].items():
                if not np.isclose(s[field], v, atol=1e-9, rtol=1e-10):
                    raise ValueError("样本统计不一致")
            if e == "E0" and s["cv"] is not None:
                s["cv"] = 0.0
            stats[k][e] = s
        if paired:
            checks = compare(arrays)
            winners[e] = checks["cheapest"]
            if e == "E4" and checks["cheapest"] != reg["cheapest"]:
                raise ValueError("胜率不一致")
            for i, p in enumerate(checks["pairs"]):
                if e == "E4" and p != reg["pairs"][i]:
                    raise ValueError("配对结果不一致")
                a, b = p["a"], p["b"]
                if i == len(pairs):
                    pairs.append(dict(a=a, b=b, stats={}))
                delta = arrays[b] - arrays[a]
                pairs[i]["stats"][e] = dict(
                    **distribution(delta, n), probability=p["lower"], ties=int(np.sum(delta == 0))
                )
    return stats, pairs, winners, e4
