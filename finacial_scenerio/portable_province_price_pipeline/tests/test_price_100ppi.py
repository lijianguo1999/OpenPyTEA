# -*- coding: utf-8 -*-

import unittest

from get_price_100ppi import (
    extract_product_map,
    normalize_results,
    parse_price_value,
    parse_quote_table,
    resolve_product,
)


class PPIPriceParsingTests(unittest.TestCase):
    def test_product_map_uses_mprice_directory(self):
        mapping = extract_product_map(
            '<a href="plist-1-397-1.html">甲醇</a>'
        )
        self.assertEqual(
            mapping["甲醇"],
            "https://www.100ppi.com/mprice/plist-1-397-1.html",
        )
        self.assertEqual(resolve_product("甲醇", mapping), (
            "甲醇", "https://www.100ppi.com/mprice/plist-1-397-1.html",
        ))

    def test_quote_table_extracts_full_quote_and_mass_price(self):
        html = """
        <table class="lp-table mb15">
          <tr><th>商品名称</th></tr>
          <tr>
            <td class="p-name"><a href="detail-1.html">甲醇</a></td>
            <td title="含量99.9%">含量99.9%</td>
            <td>山东</td><td>2,400-2,500元/吨</td><td>市场价</td>
            <td>山东省/济南市</td><td title="测试交易商">测试交易商</td>
            <td>2026-10-22</td>
          </tr>
        </table>
        """
        rows = parse_quote_table(
            html, "甲醇", "https://www.100ppi.com/mprice/plist-1-397-1.html"
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["supplier"], "测试交易商")
        self.assertEqual(rows[0]["spec"], "含量99.9%")
        self.assertEqual(rows[0]["price"], "2,400-2,500")
        self.assertEqual(rows[0]["unit"], "吨")
        normalized = normalize_results(rows)
        self.assertEqual(normalized[0]["price_per_kg"], 2.45)

    def test_price_parser_supports_ton_and_rejects_non_price_text(self):
        self.assertEqual(parse_price_value("2400元/吨"), ("2400", "吨"))
        self.assertEqual(parse_price_value("面议"), ("", ""))


if __name__ == "__main__":
    unittest.main()
