# -*- coding: utf-8 -*-

import unittest

import pandas as pd

from aggregate_province_prices import aggregate_by_province, normalize_province


class ProvincePriceTests(unittest.TestCase):
    def test_normalizes_city_and_autonomous_region(self):
        self.assertEqual(normalize_province("山东省/济南市"), "山东")
        self.assertEqual(normalize_province("广东 东莞市"), "广东")
        self.assertEqual(normalize_province("内蒙古自治区包头市"), "内蒙古")
        self.assertEqual(normalize_province("地区不明"), "")

    def test_aggregates_prices_by_chemical_and_province(self):
        quotes = pd.DataFrame(
            [
                {
                    "chemical_name": "甲醇",
                    "province": "山东",
                    "price_per_kg": 2.0,
                    "supplier": "甲",
                    "source": "生意社报价中心",
                    "region_type": "交货地",
                    "datasets": "合并-3-1",
                    "scraped_at": "2026-10-20 10:00:00",
                    "source_url": "https://example.test/1",
                },
                {
                    "chemical_name": "甲醇",
                    "province": "山东",
                    "price_per_kg": 3.0,
                    "supplier": "乙",
                    "source": "生意社报价中心",
                    "region_type": "交货地",
                    "datasets": "合并-3-1",
                    "scraped_at": "2026-10-21 10:00:00",
                    "source_url": "https://example.test/2",
                },
                {
                    "chemical_name": "甲醇",
                    "province": "山东",
                    "price_per_kg": 4.0,
                    "supplier": "丙",
                    "source": "百度爱采购",
                    "region_type": "供应商或页面地区",
                    "datasets": "合并-3-1",
                    "scraped_at": "2026-10-22 10:00:00",
                    "source_url": "https://example.test/3",
                },
            ]
        )

        result = aggregate_by_province(quotes)
        row = result.iloc[0]
        self.assertEqual(row["中位价（元/千克）"], 3.0)
        self.assertEqual(row["平均价（元/千克）"], 3.0)
        self.assertEqual(row["有效报价数"], 3)
        self.assertEqual(row["供应商数"], 3)
        self.assertEqual(row["样本状态"], "可统计")


if __name__ == "__main__":
    unittest.main()
