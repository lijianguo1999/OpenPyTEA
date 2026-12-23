"""Run the D13 Route D-1 capital-cost pilot from this repository checkout."""

import argparse
from pathlib import Path

from openpytea import io


CONFIG = Path(__file__).with_name("four_routes_capital.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "-o",
        "--output-dir",
        default="results/paper_cases/d13_dme/four_routes",
        help="Directory for generated JSON results and plots.",
    )
    args = parser.parse_args()

    # The current checkout has the io.__version__ assignment commented out.
    io.__version__ = "3.2.3-local"
    result = io.run_openpytea(CONFIG, output_dir=args.output_dir)
    print(f"Completed analyses: {', '.join(sorted(result))}")
    print(f"Results: {args.output_dir}")


if __name__ == "__main__":
    main()
