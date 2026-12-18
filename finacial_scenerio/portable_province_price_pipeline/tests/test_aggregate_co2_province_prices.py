# -*- coding: utf-8 -*-

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from aggregate_co2_province_prices import (
    aggregate_quotes,
    build_coverage,
    load_target,
    load_target_quotes,
)


class Co2ProvincePriceTests(unittest.TestCase):
    def test_alias_quotes_are_mapped_to_target_name(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            target_path = root / "target.csv"
            quote_path = root / "quotes.csv"
            pd.DataFrame([
                {
                    "chemical_name": "KOH",
                    "category": "电解质及碱",
                    "role": "input",
                    "source_section": "input",
                    "price_query_note": "片碱纯品和溶液规格需区分",
                }
            ]).to_csv(target_path, index=False, encoding="utf-8-sig")
            pd.DataFrame([
                {
                    "chemical_name": "氢氧化钾",
                    "region": "山东省/济南市",
                    "price_per_kg": "7.2",
                    "source": "生意社报价中心",
                    "supplier": "测试供应商",
                    "spec": "95%",
                    "source_url": "https://example.test/1",
                }
            ]).to_csv(quote_path, index=False, encoding="utf-8-sig")

            target = load_target(target_path)
            quotes = load_target_quotes(target, [str(quote_path)])

            self.assertEqual(quotes.iloc[0]["chemical_name"], "KOH")
            self.assertEqual(quotes.iloc[0]["matched_name"], "氢氧化钾")
            self.assertEqual(quotes.iloc[0]["match_type"], "别名匹配")
            self.assertEqual(quotes.iloc[0]["province"], "山东")

    def test_coverage_and_low_sample_status(self):
        target = pd.DataFrame([
            {"chemical_name": "KOH"},
            {"chemical_name": "H2"},
        ])
        quotes = pd.DataFrame([
            {
                "chemical_name": "KOH",
                "matched_name": "氢氧化钾",
                "match_type": "别名匹配",
                "category": "",
                "role": "",
                "source_section": "",
                "price_query_note": "",
                "province": "山东",
                "price_per_kg": 7.2,
                "supplier": "甲",
                "spec": "95%",
                "source": "生意社报价中心",
                "source_url": "https://example.test/1",
                "scraped_at": "2026-10-27 10:00:00",
            }
        ])
        stats = aggregate_quotes(quotes)
        coverage = build_coverage(target, quotes)

        self.assertEqual(stats.iloc[0]["sample_status"], "低样本")
        self.assertEqual(coverage.loc[0, "province_count"], 1)
        self.assertEqual(coverage.loc[1, "province_price_status"], "未获取省级报价")


if __name__ == "__main__":
    unittest.main()
