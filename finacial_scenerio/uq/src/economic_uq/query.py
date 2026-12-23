"""Read-only, exact queries. Ambiguous tariffs require a variant or price ID."""
import sqlite3, json
from pathlib import Path
from dataclasses import dataclass


@dataclass(frozen=True)
class Price:
    price_id: str
    value: float
    currency: str
    unit: str
    uncertainty: dict
    details: dict
    components: list


class EconomicDatabase:
    def __init__(self, path):
        self.db = sqlite3.connect(
            Path(path).resolve().as_uri() + "?mode=ro",
            uri=True,
        )
        self.db.row_factory = sqlite3.Row
        self.config = json.loads(
            self.db.execute(
                "SELECT value FROM database_metadata WHERE key='manifest'"
            ).fetchone()[0]
        )["config"]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        self.db.close()

    def get_scenario(
        self,
        region,
        year,
        commodity=None,
        variant=None,
        price_id=None,
    ):
        sql = "SELECT * FROM prices WHERE (region_id=? OR region=?) AND year=?"
        args = [region, region, year]
        if commodity is not None:
            sql += " AND (commodity_id=? OR commodity=?)"
            args.extend([commodity, commodity])
        for field, val in [
            ("variant", variant),
            ("price_id", price_id),
        ]:
            if val is not None:
                sql += f" AND {field}=?"
                args.append(val)
        result = []
        for row in self.db.execute(sql + " ORDER BY price_id", args):
            d = dict(row)
            params = {
                k: d.pop(k)
                for k in "baseline_statistic distribution calibration_status mean median std cv log_mu log_sigma gsd p05 p50 p95 minimum maximum".split()
            }
            parts = [
                dict(r)
                for r in self.db.execute(
                    "SELECT * FROM uncertainty_components WHERE price_id=? ORDER BY component",
                    (row["price_id"],),
                )
            ]
            result.append(
                Price(
                    row["price_id"],
                    row["value"],
                    row["currency"],
                    row["unit"],
                    params,
                    d,
                    parts,
                )
            )
        return result

    def get_price(
        self,
        region,
        year,
        commodity,
        variant=None,
        price_id=None,
    ):
        choices = self.get_scenario(region, year, commodity, variant, price_id)
        if len(choices) != 1:
            raise LookupError(
                f"Expected one quote, found {len(choices)}. Check commodity, variant and price_id."
            )
        return choices[0]

    def source(self, price_id):
        row = self.db.execute(
            "SELECT * FROM data_sources WHERE source_id=?",
            (price_id,),
        ).fetchone()
        if row is None:
            raise KeyError(price_id)
        data = dict(row)
        data["raw"] = json.loads(data.pop("raw_json"))
        return data
