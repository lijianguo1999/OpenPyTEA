"""Paired Monte Carlo, with the same underlying noise across E0-E4."""
import hashlib
import numpy as np

GROUPS = ("db", "paper", "transfer")
EXPERIMENTS = {
    "E0": (),
    "E1": ("db",),
    "E2": ("paper",),
    "E3": ("transfer",),
    "E4": GROUPS,
}


class Draws:
    def __init__(self, region, year, n, seed):
        self.n = n
        self.seed, self.region, self.year = seed, region, year
        self.cache = {}

    def normal(self, part):
        # The same paper evidence is one shared draw across regions. Local
        # database and transfer factors remain region-scoped unless explicitly
        # supplied with a shared scope.
        default_scope = "paper" if part["group"] == "paper" else self.region
        scope = part.get("scope", default_scope)
        key = part["group"] + "/" + part["id"]
        if (scope, key) not in self.cache:
            seed = int.from_bytes(
                hashlib.sha256(
                    (f"{self.seed}/{scope}/{self.year}/" + key).encode()
                ).digest()[:16],
                "big",
            )
            self.cache[scope, key] = np.random.default_rng(seed).standard_normal(self.n)
        return self.cache[scope, key]

    def multiplier(self, record, groups):
        z = np.zeros(self.n)
        for part in record["parts"]:
            if part["group"] in groups:
                s = part["sigma"]
                z += s * self.normal(part)
                if record["statistic"] == "mean":
                    z -= 0.5 * s * s
        return np.exp(z)

    def sample(self, records, groups):
        x = {r["key"]: r for r in records}
        out = {
            k: r["value"] * self.multiplier(r, groups)
            for k, r in x.items()
            if k != "fixed_opex"
        }
        f = x["fixed_opex"]
        fc = out["fixed_capital"] / x["fixed_capital"]["value"]
        if "linked_year_parts" in f:
            capital = x["fixed_capital"]
            parts = [z for z in capital["parts"] if not z["id"].startswith("base-year/")]
            fc = self.multiplier(dict(capital, parts=parts + f["linked_year_parts"]), groups)
        # Only the non-capital-linked portion has a separate regionalization error.
        local = self.multiplier(f, set(groups) & {"transfer"})
        residual = self.multiplier(f, set(groups) & {"paper"})
        # 已本地化的比例加成随每一笔变动费抽样，独立迁移误差仅作用于非联动部分。
        variable = sum(w * out[k] for k, w in f.get("variable_weights", {}).items())
        constant = f.get("constant", f["value"] - f["linked"])
        out["fixed_opex"] = (f["linked"] * fc + constant * local + variable) * residual
        return out


def summary(y):
    return dict(
        n=len(y),
        mean=float(y.mean()),
        std=float(y.std()),
        **dict(
            zip(
                ("p05", "p50", "p95"),
                np.percentile(y, [5, 50, 95]),
            )
        ),
    )
