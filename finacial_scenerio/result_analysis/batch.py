"""Run the 2024 D01 catalog. Each worker owns its connection and its region."""
from pathlib import Path
import argparse
import sys
import hashlib
import json
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent / "scenario_uq"
sys.path.insert(0, str(ENGINE))
from run import (
    DB,
    ROOT,
    CASE,
    EconomicDatabase,
    read,
    save,
    config,
    localize,
    simulate,
    build,
    plant,
)
from paper_uq import HOME
from sampling import EXPERIMENTS

from paths import TARGET, ANNUAL, YEAR
from proxy import planner

CFG = config("simulation")
CFG["year"] = YEAR
POWER = "electricity"
from proxy.tariffs import SUBREGIONS, BANDS, choose_power


def plan(db):
    if ANNUAL:
        return planner.plan(db, YEAR, choose_power, SUBREGIONS, BANDS)
    catalog = dict(
        db.db.execute(
            "SELECT region_id,name FROM scenarios JOIN regions USING(region_id) WHERE year=? ORDER BY region_id",
            (YEAR,),
        )
    )
    chosen = {r: choose_power(r, db.get_scenario(r, YEAR, POWER)) for r in catalog}
    eligible = sorted(
        (q.value, r)
        for r, q in chosen.items()
        if q and r.startswith("CN-") and r not in SUBREGIONS | BANDS.keys()
    )
    if not eligible or len(eligible) % 2 == 0:
        raise ValueError("Review national tariff proxy pool")
    donor = eligible[len(eligible) // 2][1]
    out = []
    for r, name in catalog.items():
        cn = r.startswith("CN-")
        q = chosen[r]
        source = r
        scores = {}
        notes = []
        if cn:
            if not q:
                source = donor
                q = chosen[source]
                scores["G"] = 5
                notes.append(f"缺省级电价，采用 {len(eligible)} 个省级 110 kV 报价的中位代表（{catalog[source]}）")
            if r in SUBREGIONS:
                scores["G"] = 4
                notes.append("仅有市域或省内局部电价")
            if r in BANDS:
                scores["S"] = 2
                notes.append("采用覆盖 110 kV 的组合电压档")
        elif not q:
            out.append(
                dict(id=r, name=name, status="missing", reason="缺少 IG、IF、IE 工业电价，未找到可核实的跨国代理")
            )
            continue
        elif q.details["variant"] != "IG":
            scores["S"] = 3 if q.details["variant"] == "IF" else 4
            notes.append(f"缺 IG，以 {q.details['variant']} 较小用电量档代理")
        base = CFG["regions"]["CN-JS" if cn else "EU-DEU"]
        opts = dict(
            base,
            name=name,
            country="China" if cn else name,
            tariff=q.details["variant"],
            power_region=source,
            commodities={"co2_kg": "carbon_dioxide_liquid" if cn else "carbon_dioxide"},
        )
        if scores:
            opts["power_proxy"] = dict(scores=scores, reason="，".join(notes))
        if not db.get_scenario(r, YEAR, opts["commodities"]["co2_kg"]):
            notes.append("未匹配 CO₂，沿用论文迁移价")
        if not db.get_scenario(r, YEAR, "activated_carbon"):
            notes.append("未匹配活性炭，沿用论文迁移价")
        out.append(
            dict(
                id=r,
                name=name,
                status="proxy" if notes else "primary",
                reason="。".join(notes) or "本地目标电价，CO₂ 与活性炭使用库内规格代理",
                settings=opts,
            )
        )
    return out, eligible


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fingerprint():
    files = [
        DB,
        ROOT / "src/openpytea/data/cepci_values.csv",
        HERE / "batch.py",
        HOME / "__init__.py",
        HOME / "pedigree.yaml",
        HERE.parent / "uq/config/pedigree_factors.yaml",
        *sorted((HOME / "D01").glob("*.json")),
        *sorted((ROOT / "src/openpytea").glob("*.py")),
        *sorted((HERE.parent / "uq/src/economic_uq").glob("*.py")),
        *sorted((ENGINE / "config").glob("*.yaml")),
        *sorted(ENGINE.glob("*.py")),
        *(CASE / (k + ".json") for k in ("project", "comparison", "parameters", "provenance")),
    ]
    if ANNUAL:
        folder = HERE.parent / "proxy"
        files += [
            HERE / "paths.py",
            *sorted(folder.glob("*.py")),
            *sorted((folder / "api_cache").glob("*.json")),
        ]
    return {str(p.relative_to(ROOT)): sha(p) for p in files}


def compute(job, tag, force):
    r = job["id"]
    folder = TARGET / "scenarios" / r
    marker = folder / "complete.json"
    sample = TARGET / "samples" / (r + ".npz")
    paths = [sample, *(folder / f for f in ("results.json", "mapping.json", "project.json"))]
    if not force and marker.exists() and all(p.is_file() for p in paths):
        if read(marker) == dict(tag=tag, checksums=[sha(p) for p in paths]):
            return "cached"
    with EconomicDatabase(DB) as db:
        project, rows = localize(
            db,
            read(CASE / "project.json"),
            read(TARGET / "paper_uq/paper_uncertainty.json"),
            r,
            YEAR,
            job["settings"],
        )
    for row in rows:
        source = job["settings"]["power_region"] if row["key"] == "electricity_kWh" else r
        source = row.get("proxy", {}).get("source", source)
        row["origin"] = source if "audit" in row else "D01"
        row["match"] = {"A": "A1", "B": "A2", "C": "C"}[row["kind"]]
        if source != r or (row["key"] == "electricity_kWh" and r in SUBREGIONS):
            row["match"] = "B1"
        if row.get("proxy", {}).get("method") == "median":
            row["origin"] = "区域中位数"
    simulate(project, rows, r, CFG, folder)
    (folder / "samples.npz").replace(sample)
    save(marker, dict(tag=tag, checksums=[sha(p) for p in paths]))
    return "done"


def main(workers, force):
    for name in ("logs", "samples", "data", "figures", "excel"):
        (TARGET / name).mkdir(parents=True, exist_ok=True)
    build(TARGET / "paper_uq")
    inputs = fingerprint()
    tag = hashlib.sha256(json.dumps([YEAR, inputs], sort_keys=True).encode()).hexdigest()
    with EconomicDatabase(DB) as db:
        jobs, pool = plan(db)
    manifest = dict(
        tag=tag,
        year=YEAR,
        case="D01",
        samples=CFG["samples"],
        seed=CFG["seed"],
        experiments=list(EXPERIMENTS),
        baseline=[
            float(plant(p).calculate_levelized_cost() * 1000)
            for p in read(CASE / "project.json")["plants"]
        ],
        proxy_pool=pool,
        inputs=inputs,
        regions=jobs,
    )
    save(TARGET / "manifest.json", manifest)
    with ProcessPoolExecutor(max_workers=workers) as executor, (TARGET / "logs/progress.log").open(
        "a"
    ) as log:
        futures = {
            executor.submit(compute, j, tag, force): j for j in jobs if j["status"] != "missing"
        }
        for future in as_completed(futures):
            job = futures[future]
            try:
                state = future.result()
            except Exception as e:
                state = "error"
                traceback.print_exception(e, file=log)
                job.update(status=state, reason=str(e))
            print(job["id"], state, flush=True)
            print(tag[:10], job["id"], state, file=log, flush=True)
    save(TARGET / "failed_scenarios.json", [j for j in jobs if j["status"] in ("missing", "error")])
    save(TARGET / "manifest.json", manifest)
    if any(j["status"] == "error" for j in jobs):
        raise RuntimeError("See logs/progress.log. Rerun to retry.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    main(args.workers, args.force)
