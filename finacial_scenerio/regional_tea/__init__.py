"""Run a standard extracted paper package against regional economic scenarios."""
from pathlib import Path
import sys

HOME = Path(__file__).resolve().parent
ROOT = HOME.parents[1]
CASES = ROOT / "outputs/hybrid-api-cli-5paper"
OUT = ROOT / "outputs/regional-tea"
DB = HOME.parent / "uq/database/economic_scenarios.sqlite"
NORMALIZATION_VERSION = 3
PILOT = ("CN-JS", "EU-DEU", "CN-YN", "EU-ISL")
# The existing standalone economic and UQ packages use absolute imports.
for directory in (
    ROOT / "src",
    HOME.parent,
    HOME.parent / "uq/src",
):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))
