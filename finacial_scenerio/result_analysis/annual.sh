#!/usr/bin/env bash
# Offline rebuild of individual D01 years. No live model calls.
set -euo pipefail
cd "$(dirname "$0")"
export OPENBLAS_NUM_THREADS=1
if [[ $# -eq 0 ]]; then set -- 2021 2022 2023 2024; fi
for year in "$@"; do
  [[ "$year" =~ ^202[1-4]$ ]] || { echo "Invalid year: $year" >&2; exit 2; }
  export D01_YEAR="$year"
  python -B batch.py --workers "${WORKERS:-4}"
  python -B collect.py
  python -B report.py
  python -B export_reports.py
  (cd ../../frontend-paper && node build-dashboard.mjs)
  python -B package_results.py
done
