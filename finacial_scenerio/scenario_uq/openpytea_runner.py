"""OpenPyTEA vectorized cash flows with externally paired draws. D01 only."""
from copy import deepcopy
import numpy as np
from openpytea.io import _build_equipment_list, _build_plant


def plant(entry):
    entry = deepcopy(entry)
    return _build_plant(entry, _build_equipment_list(entry))


def evaluate(entry, records, draws, batch=2000):
    base = {r["key"]: r["value"] for r in records}
    p = entry["plant"]
    n = len(draws["fixed_capital"])
    inputs = p["variable_opex_inputs"]
    if set(draws) != set(inputs) | {
        "fixed_capital",
        "fixed_opex",
    }:
        raise ValueError("Incomplete D01 mapping")
    y = np.empty(n)
    template = plant(entry)
    for start in range(0, n, batch):
        sl = slice(start, min(start + batch, n))
        obj = deepcopy(template)
        fc = (
            draws["fixed_capital"][sl]
            / base["fixed_capital"]
        )
        fp = draws["fixed_opex"][sl] / base["fixed_opex"]
        obj.update_configuration(
            dict(
                project_lifetime=np.full(
                    fc.size, p["project_lifetime"]
                ),
                interest_rate=np.full(
                    fc.size, p["interest_rate"]
                ),
            )
        )
        for k in inputs:
            obj.variable_opex_inputs[k]["price"] = draws[k][
                sl
            ]
        obj.fixed_capital_components = {
            k: v * fc
            for k, v in p[
                "fixed_capital_components"
            ].items()
        }
        obj.calculate_fixed_capital(fc=fc)
        obj.calculate_fixed_opex(fp=fp)
        y[sl] = 1000 * obj.calculate_levelized_cost()
        np.testing.assert_allclose(
            obj.fixed_capital,
            draws["fixed_capital"][sl],
            rtol=1e-11,
        )
        np.testing.assert_allclose(
            obj.fixed_production_costs,
            draws["fixed_opex"][sl],
            rtol=1e-11,
        )
    # Independent check with published output, 20 production years and daily loads.
    reference = (
        draws["fixed_capital"] * 0.10 / (1 - 1.10**-20)
        + draws["fixed_opex"]
    ) / 34000
    reference += sum(
        v["consumption"] * draws[k] / 100
        for k, v in inputs.items()
    )
    if not np.isfinite(y).all():
        raise ArithmeticError("Non-finite LCOP")
    np.testing.assert_allclose(y, reference, rtol=1e-10)
    return y, float(np.max(np.abs(y - reference)))
