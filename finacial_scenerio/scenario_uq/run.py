"""D01 regional LCOP comparison. Offline by default."""
import argparse
import hashlib
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [
    str(HERE.parents[1] / "src"),
    str(HERE.parent),
    str(HERE.parent / "uq/src"),
]
import numpy as np
from paper_uq import (
    build,
    save,
    read,
    OUT,
    CASE,
    ROUTES,
    ROOT,
)
from economic_uq import EconomicDatabase
from migration import localize, config, CONFIG
from sampling import Draws, EXPERIMENTS, summary
from openpytea_runner import evaluate, plant
from comparison import decomposition

DB = HERE.parent / "uq/database/economic_scenarios.sqlite"


def simulate(project, records, region, settings, folder):
    generator = Draws(
        region,
        settings["year"],
        settings["samples"],
        settings["seed"],
    )
    results = []
    pairs = []
    arrays = {}
    errors = []
    attribution = {}
    for exp, groups in EXPERIMENTS.items():
        joint = {}
        for entry, route in zip(
            project["plants"], ROUTES, strict=True
        ):
            rows = [
                r for r in records if r["route"] == route
            ]
            draws = generator.sample(rows, groups)
            y, err = evaluate(entry, rows, draws)
            errors.append(err)
            if exp == "E0":
                np.testing.assert_allclose(
                    y,
                    plant(entry).calculate_levelized_cost()
                    * 1000,
                    rtol=1e-10,
                )
            if exp == "E4":
                attribution[route] = decomposition(
                    entry, rows
                )
                for r in rows:
                    r["sample"] = summary(draws[r["key"]])
                    arrays[route + "__" + r["key"]] = draws[
                        r["key"]
                    ]
            results.append(
                dict(
                    region=region,
                    route=route,
                    experiment=exp,
                    **summary(y),
                )
            )
            joint[route] = draws
            arrays[exp + "__" + route] = y
        for key in ("co2_kg", "electricity_kWh"):
            np.testing.assert_array_equal(
                joint["GAP"][key],
                joint["Electrolysis"][key],
            )
        diff = (
            arrays[exp + "__Electrolysis"]
            - arrays[exp + "__GAP"]
        )
        pairs.append(
            dict(
                region=region,
                experiment=exp,
                gap_wins=int(sum(diff > 0)),
                ties=int(sum(diff == 0)),
                probability=float(np.mean(diff > 0)),
                **summary(diff),
            )
        )
    result = dict(
        region=region,
        paper_draw_scope="paper",
        results=results,
        paired=pairs,
        variance=attribution,
        max_abs_error=max(errors),
    )
    save(folder / "project.json", project)
    save(folder / "mapping.json", records)
    save(folder / "results.json", result)
    np.savez_compressed(folder / "samples.npz", **arrays)
    return result


def run(online=False):
    settings = config("simulation")
    papers = build(online=online)
    project = read(CASE / "project.json")
    comp = read(CASE / "comparison.json")
    original = [
        float(plant(e).calculate_levelized_cost() * 1000)
        for e in project["plants"]
    ]
    np.testing.assert_allclose(
        original,
        [670.8358466118, 961.9510775948],
        rtol=1e-10,
    )
    results = []
    with EconomicDatabase(DB) as db:
        for region, options in settings["regions"].items():
            local, rows = localize(
                db,
                project,
                papers,
                region,
                settings["year"],
                options,
            )
            result = simulate(
                local,
                rows,
                region,
                settings,
                OUT / f"{region}_{settings['year']}",
            )
            results.append(result)
            print(
                region,
                result["results"][-2:],
                result["paired"][-1],
            )
    files = [
        DB,
        ROOT / "src/openpytea/data/cepci_values.csv",
        HERE.parent / "uq/config/pedigree_factors.yaml",
        HERE.parent / "paper_uq/pedigree.yaml",
        OUT / "paper_uq/pedigree_assessment.json",
        *sorted(CONFIG.glob("*.yaml")),
        *(
            CASE / (k + ".json")
            for k in (
                "project",
                "comparison",
                "parameters",
                "provenance",
            )
        ),
    ]
    data = dict(
        settings=settings,
        original=original,
        scenarios=results,
        coverage_gaps=comp["coverage_gaps"],
        status="needs_review",
        hashes={
            str(f.relative_to(ROOT)): hashlib.sha256(
                f.read_bytes()
            ).hexdigest()
            for f in files
        },
    )
    save(OUT / "comparison.json", data)
    save(
        OUT / "paper_uq/validation.json",
        dict(
            checks=comp["checks"],
            status=comp["status"],
            coverage_gaps=comp["coverage_gaps"],
            parameters=len(papers),
        ),
    )
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--refresh-paper",
        action="store_true",
        help="Send D01 economic evidence to the configured Responses API",
    )
    args = parser.parse_args()
    from reports import write

    write(run(args.refresh_paper))
