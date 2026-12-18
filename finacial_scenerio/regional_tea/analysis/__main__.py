"""Rebuild a stored run without invoking the price engine or online reviewer."""
import argparse
from .publish import analyze, export, index, legacy, OUT, catalog
from ..run import latest


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("papers", nargs="*")
    p.add_argument("--year", type=int, default=2024)
    p.add_argument("--run")
    p.add_argument("--retry-export")
    p.add_argument("--legacy", action="store_true")
    p.add_argument("--analysis-only", action="store_true")
    args = p.parse_args()
    if args.retry_export:
        if not any(r["analysis_id"] == args.retry_export for r in catalog()):
            p.error("未知分析")
        export(args.retry_export)
        return
    if args.legacy:
        for year in [None, 2021, 2022, 2023, 2024]:
            print(index(legacy(year)))
    for paper in args.papers:
        uid = args.run or latest(paper, args.year, True)["run"]
        folder = OUT / paper / str(args.year) / uid
        if not folder.resolve().is_relative_to(OUT.resolve()):
            p.error("非法路径")
        key = analyze(folder)
        print(paper, key, flush=True)
        if not args.analysis_only:
            export(key)


if __name__ == "__main__":
    main()
