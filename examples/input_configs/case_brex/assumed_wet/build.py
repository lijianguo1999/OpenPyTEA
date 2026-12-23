"""Recreate a separate illustrative service-cost model, keeping the paper draft unchanged."""
import json
from pathlib import Path

from examples.input_configs.case_brex.run_regions import BASE, FX, DAILY, ROUTES, make_plant
from app.scenarios.engine import project_file

HERE = Path(__file__).resolve().parent
YIELD = 0.5  # assumed tonnes of black mass per tonne of packs


def build():
    entry = make_plant("BREX wet processing (assumed yield)", "pre", BASE)
    wet = make_plant("Hydrometallurgy", "hydro", BASE)
    # Scale the wet step linearly at fixed unit cost. No capacity economy is asserted.
    entry["equipment"][0]["purchased_cost"] += YIELD * wet["equipment"][0]["purchased_cost"]
    c = entry["plant"]
    c["fixed_opex_components"]["general_plant_overhead"] += (
        YIELD * wet["plant"]["fixed_opex_components"]["general_plant_overhead"]
    )
    c["operator_hourly_rate"] = {"rate": 0}  # labor included in residual
    c["plant_products"] = {"battery packs processed": {"production": DAILY, "price": 0}}
    units = {}
    for key, usage in ROUTES["hydro"][3].items():
        name = {"power": "electricity", "acid": "硫酸"}.get(key, key)
        total = ROUTES["pre"][3].get(key, 0) + YIELD * usage
        units[name] = "kWh" if key == "power" else "kg"
        c["variable_opex_inputs"][name] = {"price": BASE[key] / FX, "consumption": DAILY * total}
    del c["variable_opex_inputs"]["power"]
    project = project_file(
        {"project": {"name": "BREX"}}, {"region": "China", "year": 2024}, [entry]
    )
    project["project"] = {
        "name": "BREX wet processing – illustrative assumptions",
        "description": "Processing only. Assumed 50% black mass yield, linear costs, 0.60 CNY/kWh, 7.20 CNY/USD. Excludes pack purchases and recovered material sales. Only sulfuric acid varies.",
    }
    scenarios = [
        dict(
            id=sid,
            fx={"CNY": 1 / FX},
            fx_note="Test assumption 7.20 CNY/USD",
            proxies={"硫酸": "Illustrative, low quality. Assumed 450 kg/t packs. Grade unverified."},
            quotes={"硫酸": quote},
            retain_base=True,
            overrides={
                "electricity": {
                    "value": BASE["power"] / FX,
                    "unit": "USD/kWh",
                    "note": "No regional tariff. Fixed 0.60 CNY/kWh, 7.20 CNY/USD.",
                }
            },
        )
        for sid, quote in [("CN:上海:2021", "价格汇总:158:H"), ("CN:北京:2023", "价格汇总:872:H")]
    ]
    return project, dict(
        indices=[0],
        route_details={"0": dict(product_unit="t", units=units)},
        scenarios=scenarios,
        finance={},
    )


if __name__ == "__main__":
    project, settings = build()
    for filename, data in (("base.json", project), ("settings.json", settings)):
        (HERE / filename).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
