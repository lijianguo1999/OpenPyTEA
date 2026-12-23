"""Opt-in annual runs never write to the legacy 2024 demonstration."""
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
ANNUAL = "D01_YEAR" in os.environ
YEAR = int(os.environ.get("D01_YEAR", "2024"))
if YEAR not in range(2021, 2025):
    raise ValueError("D01_YEAR must be 2021–2024")
TARGET = (
    HERE.parents[1]
    / "outputs"
    / ("scenario-uq-annual" if ANNUAL else "scenario-uq-batch")
    / "D01"
    / str(YEAR)
)
DBPATH = HERE / "database" / (f"lcop_results_{YEAR}.sqlite" if ANNUAL else "lcop_results.sqlite")
