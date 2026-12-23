"""Offline evaluation of unseen extraction packages. Keep all scenario runs isolated."""
import argparse
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import warnings

import numpy as np

from . import CASES, OUT, ROOT, run
from .engine import cashflow, plant, units_per_tonne
from .profile import FILES, cases, case_paths
from paper_uq import read, save

HOLDOUT = ROOT / "outputs/hybrid-api-cli-remaining-5"


@contextmanager
def isolated_outputs():
    with TemporaryDirectory() as temp, patch.object(run, "OUT", Path(temp)):
        yield


def evaluate_route(entry, route, trial):
    obj = plant(entry)
    scalar = float(obj.calculate_levelized_cost()) * units_per_tonne(obj.main_product)
    expected = float(trial["lcop"]) * units_per_tonne(obj.main_product)
    ok = (
        trial["product"] == obj.main_product
        and trial["currency"] == entry["plant"]["currency"]
        and np.isclose(scalar, expected, rtol=1e-9, atol=1e-9)
    )
    detail = dict(
        route=route["id"],
        product=obj.main_product,
        currency=trial["currency"],
        scalar_per_t=scalar,
        snapshot_per_t=expected,
        scalar_ok=bool(ok),
    )
    # Component test only. Keep the paper prices and currency. No localized result is published.
    rows = route["items"]
    draws = {v["key"]: np.full(32, v["value"], dtype=float) for v in rows}
    try:
        y = cashflow(entry, rows, draws)
        np.testing.assert_allclose(y, scalar, rtol=1e-10)
        detail.update(vector_ok=True, max_abs_delta=float(np.max(np.abs(y - scalar))))
    except (AssertionError, ValueError, KeyError, TypeError) as exc:
        detail.update(vector_ok=False, vector_error=str(exc))
        if "fc" in entry["plant"]:
            fc = entry["plant"]["fc"]
            detail["capital_probe"] = dict(
                configured_fc=fc,
                original=float(obj.fixed_capital),
                unit_fc=float(obj.calculate_fixed_capital(fc=1.0)),
                restored=float(obj.calculate_fixed_capital(fc=fc)),
            )
    return detail


def inspect_package(case):
    project, profile = run.prepare(case)
    validation = read(case / "validation.json")
    checks = read(case / "comparison.json")["checks"]
    routes = [
        evaluate_route(*args)
        for args in zip(
            project["plants"], profile["routes"], validation["base_trials"], strict=True
        )
    ]
    outcome = dict(
        registered=case.name in cases(),
        hashes=profile["hashes"],
        routes=routes,
        mode=profile.get("mode"),
        legacy=profile["legacy"],
        ready=profile["ready"],
        errors=profile["errors"],
        status=profile["status"],
        gaps=profile["gaps"],
        passed_checks=sum(c["status"] == "pass" for c in checks),
        checks=len(checks),
    )
    with isolated_outputs():
        try:
            folder = run.run(case, year=2024, regions=["all"], n=2000, seed=42)
        except ValueError as exc:
            if profile["ready"] or str(exc) != "；".join(profile["errors"][:6]):
                raise
            outcome["regional"] = "blocked_at_preflight"
        else:
            data = read(folder / "results.json")
            outcome["regions"] = len(data["regions"])
            outcome["regional"] = "complete" if outcome["regions"] == 82 else "partial"
    return outcome


def metadata_control(path):
    # A non-economic edit should leave all baseline prices and physical parameters unchanged.
    with TemporaryDirectory() as temp:
        target = Path(temp) / "copy"
        target.mkdir()
        for field in (*FILES, "validation"):
            src = path / (field + ".json")

            (target / src.name).write_bytes(src.read_bytes())
        metadata = path / "publication.json"
        if not metadata.is_file():
            metadata = (
                path.parents[1] if path.parent.name == "regional-tea" else path
            ) / "task.json"
        if metadata.is_file():
            save(target / "publication.json", {"file": read(metadata).get("file")})
        _, before = run.prepare(target)
        data = read(target / "project.json")
        data["project"]["description"] = (
            data["project"].get("description", "") + " [metadata probe]"
        )
        save(target / "project.json", data)
        _, after = run.prepare(target)
        return dict(
            original=run.prepare(path)[1]["ready"],
            copy=before["ready"],
            description_change=after["ready"],
            legacy=before["legacy"],
            mode=before.get("mode"),
            same_base=[v["base"] for v in before["routes"]] == [v["base"] for v in after["routes"]],
            errors=after["errors"],
        )


def full_control():
    previous = run.latest("D09", 2024, True)
    if not previous or (previous["samples"], previous["seed"]) != (2000, 42):
        raise ValueError("D09 reference requires 2,000 samples, seed 42, 2024")
    with isolated_outputs():
        folder = run.run(CASES / "D09", year=2024, regions=["all"], n=2000, seed=42)
        data = read(folder / "results.json")

    def index(results):
        return {
            (r["id"], v["id"], e, k): s[k]
            for r in results["regions"]
            for v in r["routes"]
            for e, s in v["stats"].items()
            for k in ("mean", "p05", "p50", "p95")
        }

    a, b = index(data), index(previous)
    if a.keys() != b.keys() or len(a) != 82 * 5 * 4:
        raise ValueError("D09 region or experiment coverage mismatch")
    return dict(
        reference=previous["run"],
        region_count=len(data["regions"]),
        metrics=len(a),
        max_delta=max(abs(a[k] - b[k]) for k in a),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=HOLDOUT)
    parser.add_argument("--out", type=Path, default=OUT / "holdout-current")
    parser.add_argument("--full-control", action="store_true")
    args = parser.parse_args()
    files = sorted(args.source.glob("*/project.json"))
    if not files:
        parser.error("No input packages found")
    results = {}
    for path in files:
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always")
            try:
                outcome = inspect_package(path.parent)
            except Exception as exc:
                outcome = {"exception": f"{type(exc).__name__}: {exc}"}
            outcome["warnings"] = sorted({str(w.message) for w in seen})
            results[path.parent.name] = outcome
            print(path.parent.name, outcome.get("regional", outcome.get("exception")), flush=True)
    controls = {name: metadata_control(case_paths()[name]) for name in cases()}
    save(args.out / "benchmark.json", dict(packages=results, controls=controls))
    if args.full_control:
        save(args.out / "control.json", full_control())


if __name__ == "__main__":
    main()
