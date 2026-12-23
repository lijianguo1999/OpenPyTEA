"""Closed-form variance attribution for the D01 flat cash flow, independent factor groups."""
from itertools import permutations
import math

from sampling import GROUPS


def decomposition(entry, records):
    # Each LCOP term equals a deterministic coefficient times lognormal factors.
    rows = {r["key"]: r for r in records}
    cap = rows["fixed_capital"]
    op = rows["fixed_opex"]
    residual = [
        x for x in op["parts"] if x["group"] == "paper"
    ]
    terms = [
        (
            cap["value"] * 0.1 / (1 - 1.1**-20) / 34000,
            cap["parts"],
        ),
        (op["linked"] / 34000, cap["parts"] + residual),
        ((op["value"] - op["linked"]) / 34000, op["parts"]),
    ]
    for k, v in entry["plant"][
        "variable_opex_inputs"
    ].items():
        r = rows[k]
        mean = r["value"]
        if r["statistic"] == "median":
            mean *= math.exp(
                sum(x["sigma"] ** 2 for x in r["parts"]) / 2
            )
        terms.append(
            (mean * v["consumption"] / 100, r["parts"])
        )

    def conditional_variance(groups):
        terms_by_id = [
            (
                mean,
                {
                    (x["group"], x["id"]): x["sigma"]
                    for x in parts
                    if x["group"] in groups
                },
            )
            for mean, parts in terms
        ]
        return sum(
            a
            * b
            * math.expm1(
                sum(
                    u[i] * v[i]
                    for i in sorted(u.keys() & v.keys())
                )
            )
            for a, u in terms_by_id
            for b, v in terms_by_id
        )

    total = conditional_variance(GROUPS)
    shares = dict.fromkeys(GROUPS, 0.0)
    for order in permutations(GROUPS):
        previous = 0.0
        for i, g in enumerate(order):
            var = conditional_variance(order[: i + 1])
            shares[g] += (var - previous) / (6 * total)
            previous = var
    return dict(
        mean=sum(m for m, _ in terms),
        std=math.sqrt(total),
        shares=shares,
    )
