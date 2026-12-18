"""Explicit paid refresh. Computation itself always uses validated local cache."""
import argparse
from batch import EconomicDatabase, DB
from proxy.advisor import advice

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("group", choices=["CN", "EU", "materials"])
    with EconomicDatabase(DB) as db:
        print(len(advice(db, parser.parse_args().group, refresh=True)))
