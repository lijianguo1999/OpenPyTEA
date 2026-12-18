# -*- coding: utf-8 -*-

import unittest

import pandas as pd

from estimate_co2_historical_province_prices import (
    build_estimates,
    calculate_price_factors,
)


class HistoricalProvincePriceTests(unittest.TestCase):
    def setUp(self):
        self.ppi = pd.DataFrame([
            {"province": "山东省", "province_short": "山东", "province_code": "370000000000", "year": 2021, "ppi_index": 110.0},
            {"province": "山东省", "province_short": "山东", "province_code": "370000000000", "year": 2022, "ppi_index": 105.0},
            {"province": "山东省", "province_short": "山东", "province_code": "370000000000", "year": 2023, "ppi_index": 96.0},
            {"province": "山东省", "province_short": "山东", "province_code": "370000000000", "year": 2024, "ppi_index": 98.0},
            {"province": "江苏省", "province_short": "江苏", "province_code": "320000000000", "year": 2021, "ppi_index": 108.0},
            {"province": "江苏省", "province_short": "江苏", "province_code": "320000000000", "year": 2022, "ppi_index": 104.0},
            {"province": "江苏省", "province_short": "江苏", "province_code": "320000000000", "year": 2023, "ppi_index": 97.0},
            {"province": "江苏省", "province_short": "江苏", "province_code": "320000000000", "year": 2024, "ppi_index": 99.0},
        ])

    def test_chain_factor_is_normalized_to_2024(self):
        factors = calculate_price_factors(self.ppi)
        shandong = factors[factors["province_short"].eq("山东")].set_index("year")
        self.assertAlmostEqual(shandong.loc[2024, "price_factor_to_anchor"], 1.0)
        self.assertAlmostEqual(
            shandong.loc[2021, "price_factor_to_anchor"],
            100 / 105 * 100 / 96 * 100 / 98,
        )

    def test_province_anchor_and_national_fallback(self):
        target = pd.DataFrame([
            {"chemical_name": "甲醇", "category": "溶剂", "role": "input", "source_section": "测试", "price_query_note": ""},
            {"chemical_name": "无报价品", "category": "测试", "role": "input", "source_section": "测试", "price_query_note": ""},
        ])
        province_stats = pd.DataFrame([{
            "chemical_name": "甲醇", "province": "山东", "matched_name": "甲醇",
            "median_price_per_kg": 3.0, "avg_price_per_kg": 3.1,
            "min_price_per_kg": 2.8, "max_price_per_kg": 3.4,
            "valid_count": 4, "supplier_count": 2, "spec_count": 1,
            "latest_scraped_at": "2026-10-27", "source_urls": "https://example.test/a",
        }])
        details = pd.DataFrame([
            {"chemical_name": "甲醇", "matched_name": "甲醇", "price_per_kg": 3.0, "supplier": "甲", "spec": "A", "scraped_at": "2026-10-27", "source_url": "https://example.test/a"},
            {"chemical_name": "甲醇", "matched_name": "甲醇", "price_per_kg": 4.0, "supplier": "乙", "spec": "B", "scraped_at": "2026-10-27", "source_url": "https://example.test/b"},
        ])
        estimates, coverage = build_estimates(target, province_stats, details, self.ppi)
        shandong_2024 = estimates.query("chemical_name == '甲醇' and province == '山东' and year == 2024").iloc[0]
        jiangsu_2024 = estimates.query("chemical_name == '甲醇' and province == '江苏' and year == 2024").iloc[0]
        missing = estimates.query("chemical_name == '无报价品'").iloc[0]
        self.assertEqual(shandong_2024["anchor_type"], "省级当前报价锚点")
        self.assertEqual(shandong_2024["estimated_median_price_per_kg"], 3.0)
        self.assertEqual(jiangsu_2024["anchor_type"], "全国当前报价中位数替代")
        self.assertEqual(jiangsu_2024["estimated_median_price_per_kg"], 3.5)
        self.assertEqual(missing["estimate_status"], "缺少价格锚点")
        self.assertEqual(coverage.loc[coverage["chemical_name"].eq("无报价品"), "coverage_status"].iloc[0], "缺少价格锚点")


if __name__ == "__main__":
    unittest.main()
