"""D01 acceptance run. The existing project is used only for regression checks."""
from copy import deepcopy
import json
import math
from pathlib import Path
import tempfile
import zipfile
from app.scenarios.service import prepare
from app.extraction.protocol import check
from app.scenarios.engine import execute, artifacts
from app.routers.scenarios import Batch
from openpytea.io import run_openpytea

HERE = Path(__file__).parent


def normalized(raw):
    plants = []
    details = {}
    for i, entry in enumerate(deepcopy(raw["project"])):
        c = entry["plant"]
        equipment = entry["equipment"]
        cap = c["fixed_capital_components"]
        fixed = c["fixed_opex_components"]
        # Table S1. Match sum of rounded PCE components to the reported subtotal.
        equipment[1]["purchased_cost"] -= 1
        for e in equipment:
            e.update(
                erection_factor=0.25,
                instrumentation_factor=0.06,
                piping_factor=0.1,
                electrical_factor=0.1,
                civil_factor=0.2,
                structural_factor=0,
                lagging_factor=0,
                material_factor=1,
            )
        fixed_costs = dict(
            supervision_costs=0,
            direct_salary_overhead=0,
            laboratory_charges=fixed["laboratory_charges"],
            maintenance_costs=fixed["maintenance"] + fixed["electrolysis_cells_stack_renovation"],
            taxes_insurance_costs=fixed["insurance"] + fixed["taxes"],
            rent_of_land_costs=0,
            environmental_charges=0,
            operating_supplies=0,
            general_plant_overhead=fixed["plant_overheads_and_general_expenses"],
            interest_working_capital=0,
            patents_royalties=0,
            distribution_selling_costs=0,
            RnD_costs=0,
        )
        inputs = {}
        units = {}
        for k, v in c["variable_opex_inputs"].items():
            # Recompute from SI S2 rather than retaining rounded model arithmetic.
            if k == "solid_carbon_feed":
                v["consumption"] = 3311688 / v["price"]
            scale = 1000 if v["unit"] == "tonne/year" else 1
            name = {
                "carbon_dioxide_feed": "CO₂_feed",
                "electricity_conversion": "conversion_electricity",
                "electricity_separation": "separation_electricity",
                "deionized_water": "deionised_water",
            }.get(k, k)
            units[name] = "kg" if scale == 1000 else v["unit"].split("/")[0]
            inputs[name] = dict(
                consumption=v["consumption"] * scale / 340, price=v["price"] / scale
            )
        details[str(i)] = dict(product_unit="kg", units=units)
        production = c["plant_products"]["carbon_monoxide"]["production"] / 340
        entry["plant"] = dict(
            plant_name=entry["name"],
            process_type=c["process_type"],
            country="United States",
            region="Gulf Coast",
            currency="USD",
            interest_rate=0.1,
            project_lifetime=20,
            plant_utilization=340 / 365,
            tax_rate=None,
            working_capital=0,
            working_weeks_per_year=49,
            working_shifts_per_week=5,
            operators_hired=c["operators_hired"],
            operator_hourly_rate={"rate": fixed["operating_labour"] / c["operators_hired"] / 1960},
            plant_products={"CO": {"production": production, "price": None}},
            variable_opex_inputs=inputs,
            fixed_capital_components={
                "osbl": 0,
                "dne": sum(
                    cap[x]
                    for x in (
                        "engineering_and_supervision",
                        "construction_expenses",
                        "contractor_fees",
                    )
                ),
                "contingency": cap["contingency_fees"],
            },
            fixed_opex_components=fixed_costs,
            fixed_opex_factors=dict(
                patents_royalties=0, distribution_selling=0, rnd=0, working_capital_interest=0
            ),
            capex_ramp=[1],
            production_ramp=[1],
            fixed_opex_ramp=[1],
            variable_opex_ramp=[1],
        )
        plants.append(entry)
    return (
        dict(
            project=dict(name="D01 CO", description="S1–S3, 2020 USD investment basis"),
            plants=plants,
            active_plant=0,
            analysis={},
            output={},
        ),
        details,
    )


def run():
    raw = json.loads((HERE / "extracted.json").read_text())
    base, details = normalized(raw)
    for i in (0, 1):
        details[str(i)]["reference"] = dict(
            capex=[69170575, 105303909][i],
            fixed_opex=[4724797, 8349387][i],
            annual_production=34000000,
            absolute_tolerance=1,
            annual_input_costs={
                "CO₂_feed": [1135952, 2223492][i],
                "conversion_electricity": [4787251, 8701299][i],
                "separation_electricity": [738363, 850820][i],
                **({"deionised_water": 222216} if i else {"solid_carbon_feed": 3311688}),
            },
        )
    profile = dict(
        indices=[0, 1],
        route_details=details,
        finance=dict(interest_rate=0.1, project_lifetime=20),
        scenarios=[
            dict(
                id="CN:江苏:2024",
                fx=dict(CNY=1 / 7.2),
                fx_note="Test assumption 7.2 CNY/USD",
                quotes={"electricity": "价格汇总:3637:H"},
                proxies={
                    "CO2": "Generic liquid CO2 price proxy; no logistics or vaporization",
                    "活性炭": "Generic activated carbon as a Norit proxy",
                },
                retain_base=True,
            ),
            dict(
                id="EU:DEU_2024",
                retain_base=True,
                proxies={
                    "CO2": "Workbook CO2 price as a feedstock proxy; supply boundary unverified"
                },
            ),
            dict(
                id="custom",
                region="Contract",
                year=2024,
                retain_base=True,
                overrides={"electricity": dict(value=0.05, unit="USD/kWh", note="Test assumption")},
            ),
        ],
    )
    batch = Batch(project=base, **profile).model_dump(exclude_none=True)
    _, rows, metadata = prepare(batch, None)
    execute(base, rows)
    for r in rows:
        print(
            r["route"],
            r["scenario"]["region"],
            r["status"],
            r.get("error"),
            r["gaps"],
            r.get("result"),
        )
    assert len(rows) == 6 and all(r["status"] == "completed" for r in rows)
    archive = HERE / "results.zip"
    archive.write_bytes(
        artifacts(
            base,
            rows,
            dict(
                metadata,
                profile=profile,
                source="D01 main paper and SI tables S1–S3",
                raw_provenance=raw["provenance"],
                normalization="See run.py and README.md in the source directory. Reference checks use S1–S3 totals before replacement.",
            ),
        )
    )
    with zipfile.ZipFile(archive) as z:
        z.extractall(HERE / "results")
    ref = json.loads((HERE.parent / "project.json").read_text())
    for f in sorted((HERE / "results").glob("scenario_*/project.json")):
        with tempfile.TemporaryDirectory() as tmp:
            data = json.loads(f.read_text())
            assert not check(data)["gaps"]
            run_openpytea(f, tmp)
            for entry in data["plants"]:
                expected = next(r for r in rows if r["entry"] == entry)
                record = next(
                    json.loads(p.read_text())
                    for p in Path(tmp).glob("*/*_plant_results.json")
                    if json.loads(p.read_text())["plant_configuration"]["plant_name"]
                    == entry["name"]
                )
                assert math.isclose(
                    record["metrics"]["levelized_cost"], expected["result"]["lcop"], abs_tol=1e-10
                )
    from openpytea.io import _build_plant, _build_equipment_list

    for i, entry in enumerate(ref["plants"]):
        plant = _build_plant(entry, _build_equipment_list(entry))
        plant.calculate_all()
        for r in rows:
            if r["index"] != i:
                continue
            changes = (
                sum(
                    (d["final"] - d["original"]) * d["consumption"]
                    for d in r["decisions"]
                    if "consumption" in d
                )
                / 100000
            )
            assert math.isclose(
                plant.levelized_cost + changes, r["result"]["lcop"], abs_tol=1e-7
            ), (plant.levelized_cost, changes, r)
    for name, data in (("base.json", base), ("settings.json", profile)):
        (HERE / name).write_text(json.dumps(data, ensure_ascii=False, indent=2))
    with zipfile.ZipFile(archive, "a", zipfile.ZIP_DEFLATED) as z:
        for name in ("base.json", "settings.json", "extracted.json", "run.py"):
            z.write(HERE / name, name)
        z.writestr("D01.md", (HERE / "README.md").read_text().replace("](results/", "]("))
    print("Independent baseline, price × quantity delta & exported project replay passed.")


if __name__ == "__main__":
    run()
