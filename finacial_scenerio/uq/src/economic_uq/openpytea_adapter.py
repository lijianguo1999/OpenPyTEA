import math

from pathlib import Path
import sys

# 保留 PYTHONPATH=uq/src 的独立经济库入口。
ROOT = str(Path(__file__).resolve().parents[4])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from finacial_scenerio.unit_adapter import UNITS, compatible, scale as unit_scale


def select_quotes(candidates, target, proxy):
    """预检与正式计算共用同一筛选规则。优先同维度，跨维度需匹配审核过的单位对。"""
    if not target:
        return candidates
    direct = [p for p in candidates if compatible(p.unit, target)]
    if (direct or not proxy or proxy.get("target_unit") != target
            or target not in UNITS or proxy.get("source_unit") not in UNITS):
        return direct
    return [p for p in candidates if p.unit == proxy.get("source_unit")]


class OpenPyTEAAdapter:
    def __init__(self, db):
        self.db = db

    def convert(
        self,
        price,
        *,
        currency,
        unit,
        fx=None,
        enable_uncertainty=True,
    ):
        """Return native price fields and a separate audit record for one marginal."""
        scale = 1 / unit_scale(price.unit, unit)
        rates = {
            "EUR": price.details.get("usd_per_eur"),
            **(fx or {}),
            "USD": 1.0,
        }
        rate = 1
        if currency != price.currency:
            for code in [currency, price.currency]:
                x = rates.get(code)
                if not x or x <= 0 or not math.isfinite(x):
                    raise ValueError(f"Missing positive USD per {code}")
            rate = rates[price.currency] / rates[currency]
        config = {"price": price.value * rate * scale}
        audit = dict(
            price_id=price.price_id,
            original=price.value,
            unit_factor=scale,
            fx_factor=rate,
            source_unit=price.currency + "/" + price.unit,
            target_unit=currency + "/" + unit,
            status=price.uncertainty["calibration_status"],
            components=price.components,
            scope="single marginal only; shared draws require external joint sampling",
        )
        u = price.uncertainty
        if not enable_uncertainty:
            config["price_uncertainty"] = {
                "dist_id": 1,
                "std": 0,
            }
        elif u["distribution"] == "lognormal":
            mu = u["log_mu"] + math.log(rate * scale)
            sigma = u["log_sigma"]
            tail = self.db.config["distribution_rules"]["log_tail_sigma"]
            if tail <= 0:
                raise ValueError("Require positive tail cutoff")
            config["price_uncertainty"] = dict(
                dist_id=2,
                loc=mu,
                std=sigma,
                min=0,
                max=math.exp(mu + tail * sigma),
            )
        else:
            raise ValueError(
                "No supported marginal distribution. Review assumptions or request deterministic mode."
            )
        return config, audit

    def to_price_config(self, price, **kwargs):
        return self.convert(price, **kwargs)[0]
