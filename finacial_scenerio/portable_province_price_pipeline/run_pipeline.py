# -*- coding: utf-8 -*-
"""统一运行报价采集、省级统计、PPI 下载和历史价格估算。"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="运行省级化学品价格采集与 PPI 估算流程")
    parser.add_argument("--input", default="data/chemicals.csv", help="目标化学品 CSV")
    parser.add_argument("--col", default="chemical_name", help="目标化学品名称列")
    parser.add_argument("--start-year", type=int, default=2021)
    parser.add_argument("--end-year", type=int, default=2024)
    parser.add_argument("--anchor-year", type=int, default=2024)
    parser.add_argument("--max-items", type=int, default=50)
    parser.add_argument("--max-pages", type=int, default=0)
    parser.add_argument("--sleep", type=float, default=1.5)
    parser.add_argument("--cookie", default="")
    parser.add_argument("--alias-quotes", default="data/alias_quotes.csv")
    parser.add_argument("--skip-scrape", action="store_true", help="使用已有报价，跳过生意社抓取")
    parser.add_argument("--skip-ppi", action="store_true", help="使用已有 PPI，跳过国家统计局下载")
    return parser.parse_args()


def run(command: list[str]) -> None:
    print("+", " ".join(command), flush=True)
    subprocess.run(command, cwd=ROOT, check=True)


def main() -> None:
    args = parse_args()
    python = sys.executable
    input_path = str(Path(args.input))
    quotes_path = "output/100ppi/quotes.csv"
    province_stats = "output/co2_province_prices.csv"
    province_details = "output/co2_province_quotes.csv"
    ppi_path = f"output/nbs_provincial_ppi_{args.start_year}_{args.end_year}.csv"
    estimate_path = (
        f"output/co2_province_prices_{args.start_year}_{args.end_year}_ppi_estimated.csv"
    )
    coverage_path = (
        f"output/co2_province_prices_{args.start_year}_{args.end_year}_coverage.csv"
    )

    if not args.skip_scrape:
        command = [
            python, "get_price_100ppi.py",
            "--input", input_path,
            "--col", args.col,
            "--quotes-output", quotes_path,
            "--result-summary", "output/100ppi/summary.csv",
            "--filled-output", "output/100ppi/filled.csv",
            "--max-items", str(args.max_items),
            "--max-pages", str(args.max_pages),
            "--sleep", str(args.sleep),
        ]
        if args.cookie:
            command.extend(["--cookie", args.cookie])
        run(command)
    elif not (ROOT / quotes_path).exists():
        raise SystemExit(f"跳过抓取时必须存在: {ROOT / quotes_path}")

    aggregate_command = [
        python, "aggregate_co2_province_prices.py",
        "--target", input_path,
        "--quotes", quotes_path,
        "--stats-output", province_stats,
        "--details-output", province_details,
        "--coverage-output", "output/co2_province_coverage.csv",
    ]
    alias_path = ROOT / args.alias_quotes
    if alias_path.exists() and alias_path.stat().st_size:
        aggregate_command.extend(["--quotes", args.alias_quotes])
    run(aggregate_command)

    if not args.skip_ppi:
        run([
            python, "get_nbs_provincial_ppi.py",
            "--start-year", str(args.start_year),
            "--end-year", str(args.end_year),
            "--output", ppi_path,
        ])
    elif not (ROOT / ppi_path).exists():
        raise SystemExit(f"跳过 PPI 下载时必须存在: {ROOT / ppi_path}")

    run([
        python, "estimate_co2_historical_province_prices.py",
        "--target", input_path,
        "--province-stats", province_stats,
        "--details", province_details,
        "--ppi", ppi_path,
        "--anchor-year", str(args.anchor_year),
        "--output", estimate_path,
        "--coverage-output", coverage_path,
    ])
    print(f"完成。历史估算结果: {ROOT / estimate_path}")


if __name__ == "__main__":
    main()
