# -*- coding: utf-8 -*-
"""生意社 100ppi 报价中心爬虫。

这个脚本沿用 ``get_price_baidu_b2b_v7.5.py`` 的输入、汇总和回填接口，
但把百度商品卡片替换成生意社 ``/mprice/plist-*.html`` 报价表。

生意社报价中心是分页的服务商报价，不是单一基准价，因此每条记录会保留
规格、品牌/产地、报价类型、交货地、交易商和发布时间。
"""

from __future__ import annotations

import argparse
import logging
import re
import time
from pathlib import Path
from urllib.parse import urljoin

import pandas as pd
import requests
from bs4 import BeautifulSoup
from tqdm import tqdm

from price_fill_common import (
    QUOTE_COLUMNS,
    SUMMARY_COLUMNS,
    aggregate_quotes,
    fill_price_copy,
    parse_price_range,
    price_to_kg,
    strict_product_title_match,
    unique_names_from_csv,
    write_records,
)


log = logging.getLogger(__name__)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)

PPI_BASE_URL = "https://www.100ppi.com"
PPI_MPRICE_URL = f"{PPI_BASE_URL}/mprice/"
PPI_SOURCE = "生意社报价中心"
PPI_QUOTE_COLUMNS = QUOTE_COLUMNS + [
    "product_name",
    "spec",
    "brand_origin",
    "quote_type",
    "published_at",
]
_PRODUCT_HREF_RE = re.compile(r"(?:^|/)plist-1-(\d+)-(\d+)\.html(?:$|[?#])")
_PRICE_RE = re.compile(
    r"(?P<value>\d[\d,.]*(?:\s*[-~至]\s*\d[\d,.]*)?\s*万?)\s*"
    r"(?:元\s*/\s*)?(?P<unit>吨|公吨|千克|公斤|kg|kgs|克|g|斤|磅|lb|毫克|mg|升|L|l|毫升|mL|ml)?",
    re.IGNORECASE,
)
_HW_CHECK_RE = re.compile(r"_0x2\s*=\s*[\"']([^\"']+)[\"']")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="生意社 100ppi 报价中心化学品价格采集",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--input", default="data/chemicals.csv", help="输入 CSV")
    parser.add_argument("--col", default="chemical_name", help="化学品名称列")
    parser.add_argument("--output-dir", default="output/100ppi/items", help="普通逐品种结果目录")
    parser.add_argument("--output-abundant", default="output/100ppi/abundant", help="报价不少于 8 条的目录")
    parser.add_argument("--summary", default="output/100ppi/summary_items.csv", help="普通汇总文件")
    parser.add_argument("--summary-abundant", default="output/100ppi/summary_abundant_items.csv", help="充足报价汇总文件")
    parser.add_argument("--failed", default="output/100ppi/failed.csv", help="失败清单")
    parser.add_argument("--quotes-output", default="output/100ppi/quotes.csv", help="统一报价明细")
    parser.add_argument("--result-summary", default="output/100ppi/summary.csv", help="统一价格汇总")
    parser.add_argument("--filled-output", default="output/100ppi/filled.csv", help="回填后的输入副本")
    parser.add_argument("--overwrite-existing", action="store_true", help="覆盖输入中已有价格")
    parser.add_argument("--query", action="append", default=[], help="只抓指定名称，可重复")
    parser.add_argument("--limit", type=int, default=0, help="只处理前 N 个名称，0 表示全部")
    parser.add_argument("--max-items", type=int, default=50, help="每个名称最多保留的报价条数")
    parser.add_argument("--max-pages", type=int, default=0, help="每个名称最多抓取页数，0 表示直到没有下一页")
    parser.add_argument("--sleep", type=float, default=1.5, help="请求之间的最小等待秒数")
    parser.add_argument("--timeout", type=float, default=30.0, help="HTTP 超时秒数")
    parser.add_argument("--retries", type=int, default=3, help="单页最大重试次数")
    parser.add_argument("--cookie", default="", help="可选 HW_CHECK Cookie；也可用 PPI_HW_CHECK 环境变量")
    parser.add_argument("--no-auto-hw-check", action="store_true", help="不根据安全检查页面设置 HW_CHECK Cookie")
    parser.add_argument("--user-agent", default=(
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ))
    parser.add_argument("--debug-html", action="store_true", help="保存页面 HTML 调试文件")
    return parser.parse_args()


def _normalize_key(value: object) -> str:
    return re.sub(r"[\s\-_,，。;；:：()（）\[\]【】/\\]+", "", str(value or "").strip().lower())


def _safe_filename(value: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", value)


class PPIClient:
    """单会话低频客户端，避免多线程同时触发站点风控。"""

    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": args.user_agent,
            "Referer": PPI_BASE_URL + "/",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        })
        cookie = args.cookie.strip()
        if not cookie:
            import os
            cookie = os.getenv("PPI_HW_CHECK", "").strip()
        if cookie:
            self.session.cookies.set("HW_CHECK", cookie, domain="www.100ppi.com", path="/")
        self._last_request = 0.0
        self._hw_check_attempted = bool(cookie)

    @staticmethod
    def _is_hw_check(response: requests.Response) -> bool:
        text = response.text[:30000]
        return "正在进行安全检查" in text or "document.cookie" in text and "HW_CHECK" in text

    def _set_hw_check_from_page(self, text: str) -> bool:
        if self.args.no_auto_hw_check or self._hw_check_attempted:
            return False
        match = _HW_CHECK_RE.search(text)
        if not match:
            return False
        self.session.cookies.set("HW_CHECK", match.group(1), domain="www.100ppi.com", path="/")
        self._hw_check_attempted = True
        log.info("已按安全检查页面设置会话 Cookie，将重试当前请求")
        return True

    def get(self, url: str) -> str | None:
        for attempt in range(max(1, self.args.retries)):
            elapsed = time.monotonic() - self._last_request
            if elapsed < self.args.sleep:
                time.sleep(self.args.sleep - elapsed)
            try:
                response = self.session.get(url, timeout=self.args.timeout)
                self._last_request = time.monotonic()
                response.raise_for_status()
                response.encoding = response.apparent_encoding or "utf-8"
                if self._is_hw_check(response):
                    if self._set_hw_check_from_page(response.text):
                        continue
                    log.error("生意社返回安全检查页面；请用 --cookie 或 PPI_HW_CHECK 提供 HW_CHECK Cookie")
                    return None
                if len(response.content) < 500:
                    raise ValueError(f"响应内容过短: {len(response.content)} 字节")
                return response.text
            except Exception as exc:
                if attempt + 1 >= max(1, self.args.retries):
                    log.warning("请求失败 [%s]: %s", url, str(exc)[:180])
                    return None
                time.sleep(min(2.0 * (attempt + 1), 8.0))
        return None


def extract_product_map(html: str, base_url: str = PPI_MPRICE_URL) -> dict[str, str]:
    """从报价中心首页提取精确品种名到分页 URL 的映射。"""
    soup = BeautifulSoup(html, "lxml")
    result: dict[str, str] = {}
    for anchor in soup.find_all("a", href=True):
        match = _PRODUCT_HREF_RE.search(anchor["href"])
        name = anchor.get_text(" ", strip=True)
        if not match or not name:
            continue
        url = urljoin(base_url, anchor["href"])
        result.setdefault(name, url)
    return result


def resolve_product(name: str, product_map: dict[str, str]) -> tuple[str, str] | None:
    key = _normalize_key(name)
    if not key:
        return None
    exact = [(product, url) for product, url in product_map.items() if _normalize_key(product) == key]
    if len(exact) == 1:
        return exact[0]
    # 允许“甲醇(工业级)”这类输入匹配“甲醇”，但仅在候选唯一时放行。
    fuzzy = [(product, url) for product, url in product_map.items()
             if key in _normalize_key(product) or _normalize_key(product) in key]
    if len(fuzzy) == 1:
        return fuzzy[0]
    return None


def _cell_text(cell) -> str:
    return re.sub(r"\s+", " ", cell.get_text(" ", strip=True)).strip()


def parse_price_value(price_raw: str) -> tuple[str, str]:
    match = _PRICE_RE.search(price_raw or "")
    if not match:
        return "", ""
    price = match.group("value").replace(" ", "")
    unit = (match.group("unit") or "").strip()
    return price, unit


def parse_quote_table(html: str, chemical_name: str, source_url: str,
                      max_items: int = 50, debug_path: Path | None = None) -> list[dict]:
    if debug_path is not None:
        debug_path.parent.mkdir(parents=True, exist_ok=True)
        debug_path.write_text(html, encoding="utf-8")
    soup = BeautifulSoup(html, "lxml")
    table = soup.find("table", class_=lambda classes: classes and "lp-table" in classes)
    if table is None:
        return []
    rows: list[dict] = []
    for row in table.find_all("tr"):
        cells = row.find_all("td", recursive=False)
        if len(cells) < 8:
            continue
        title_anchor = cells[0].find("a", href=True)
        title = title_anchor.get_text(" ", strip=True) if title_anchor else _cell_text(cells[0])
        if not strict_product_title_match(title, chemical_name):
            continue
        price_raw = _cell_text(cells[3])
        price, unit = parse_price_value(price_raw)
        if not price:
            continue
        detail_url = urljoin(source_url, title_anchor["href"]) if title_anchor else source_url
        supplier = cells[6].get("title", "").strip() or _cell_text(cells[6])
        rows.append({
            "chemical_name": chemical_name,
            "product_name": title,
            "title": title,
            "spec": cells[1].get("title", "").strip() or _cell_text(cells[1]),
            "brand_origin": _cell_text(cells[2]),
            "price_raw": price_raw,
            "price": price,
            "unit": unit,
            "quote_type": _cell_text(cells[4]),
            "region": _cell_text(cells[5]),
            "supplier": supplier,
            "published_at": _cell_text(cells[7]),
            "url": detail_url,
            "source_url": detail_url,
            "search_url": source_url,
            "scraped_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "match_method": "exact_product_name",
        })
        if len(rows) >= max_items:
            break
    return rows


def _next_page_url(first_url: str, page_number: int) -> str:
    match = _PRODUCT_HREF_RE.search(first_url)
    if not match:
        raise ValueError(f"无法识别生意社分页 URL: {first_url}")
    product_id = match.group(1)
    return f"{PPI_BASE_URL}/mprice/plist-1-{product_id}-{page_number}.html"


def scrape_chemical(client: PPIClient, chemical_name: str, product_url: str,
                    max_items: int, max_pages: int, debug_html: bool) -> list[dict]:
    all_rows: list[dict] = []
    seen: set[tuple[str, ...]] = set()
    page_number = 1
    while True:
        if max_pages and page_number > max_pages:
            break
        page_url = _next_page_url(product_url, page_number)
        html = client.get(page_url)
        if not html:
            break
        rows = parse_quote_table(
            html,
            chemical_name,
            page_url,
            max_items=max_items,
            debug_path=(Path("debug_html") / f"{_safe_filename(chemical_name)}_{page_number}.html")
            if debug_html else None,
        )
        if not rows:
            break
        for row in rows:
            key = tuple(str(row.get(field, "")) for field in ("title", "spec", "supplier", "price_raw", "published_at", "region"))
            if key not in seen:
                seen.add(key)
                all_rows.append(row)
                if len(all_rows) >= max_items:
                    return all_rows[:max_items]
        page_number += 1
    return all_rows[:max_items]


def normalize_results(rows: list[dict]) -> list[dict]:
    """解析区间价格并换算为元/千克；非质量单位保留但不参与质量均价。"""
    normalized: list[dict] = []
    for row in rows:
        representative, low, high = parse_price_range(row.get("price", ""))
        row["price_low"] = low
        row["price_high"] = high
        row["price_per_kg"] = price_to_kg(representative, row.get("unit", ""))
        row["source"] = PPI_SOURCE
        normalized.append(row)
    return normalized


def _append_csv(rows: list[dict], path: str, columns: list[str]) -> None:
    if not rows:
        return
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame(rows, columns=columns)
    frame.to_csv(destination, mode="a", index=False, encoding="utf-8-sig",
                 header=not destination.exists())


def save_item(rows: list[dict], chemical_name: str, output_dir: str) -> None:
    if not rows:
        return
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    path = destination / f"{_safe_filename(chemical_name)}.csv"
    pd.DataFrame(rows, columns=PPI_QUOTE_COLUMNS).to_csv(path, index=False, encoding="utf-8-sig")


def _load_existing(path: Path, chemical_name: str) -> list[dict]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    try:
        rows = pd.read_csv(path, dtype=str, keep_default_na=False).to_dict("records")
    except Exception:
        return []
    return normalize_results([
        row for row in rows if strict_product_title_match(row.get("title", ""), chemical_name)
    ])


def load_chemicals(path: str, column: str) -> list[str]:
    try:
        return unique_names_from_csv(path, column)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc


def main() -> None:
    args = parse_args()
    if args.limit < 0 or args.max_items < 1 or args.max_pages < 0:
        raise SystemExit("--limit、--max-pages 不能小于 0，--max-items 必须大于 0")
    input_stem = Path(args.input).stem
    result_dir = Path("output/100ppi")
    args.quotes_output = args.quotes_output or str(result_dir / f"{input_stem}_100ppi_quotes.csv")
    args.result_summary = args.result_summary or str(result_dir / f"{input_stem}_100ppi_summary.csv")
    args.filled_output = args.filled_output or str(result_dir / f"{input_stem}_生意社补价.csv")

    chemicals = args.query or load_chemicals(args.input, args.col)
    if args.limit:
        chemicals = chemicals[:args.limit]
    Path(args.output_dir).mkdir(parents=True, exist_ok=True)
    Path(args.output_abundant).mkdir(parents=True, exist_ok=True)
    client = PPIClient(args)

    log.info("加载生意社报价品种映射")
    listing_html = client.get(PPI_MPRICE_URL)
    if not listing_html:
        raise SystemExit("无法获取生意社 /mprice/ 品种列表")
    product_map = extract_product_map(listing_html)
    log.info("报价中心发现 %d 个品种", len(product_map))

    quotes: list[dict] = []
    summaries: list[dict] = []
    failed: list[dict] = []
    for chemical_name in tqdm(chemicals, desc="生意社报价", unit="种"):
        resolved = resolve_product(chemical_name, product_map)
        if not resolved:
            reason = "报价中心没有唯一匹配的品种链接"
            log.warning("%s: %s", chemical_name, reason)
            summary = aggregate_quotes(chemical_name, PPI_SOURCE, [], empty_reason=reason,
                                       scraped_at=time.strftime("%Y-%m-%d %H:%M:%S"))
            summaries.append(summary)
            failed.append({"chemical_name": chemical_name, "reason": "product_not_found",
                           "failed_at": time.strftime("%Y-%m-%d %H:%M:%S")})
            continue
        source_name, product_url = resolved
        log.info("抓取 %s -> %s", chemical_name, source_name)
        rows = normalize_results(scrape_chemical(client, chemical_name, product_url,
                                                  args.max_items, args.max_pages, args.debug_html))
        summary = aggregate_quotes(chemical_name, PPI_SOURCE, rows,
                                   scraped_at=(rows[0]["scraped_at"] if rows else time.strftime("%Y-%m-%d %H:%M:%S")),
                                   empty_reason="生意社报价页没有名称匹配且含数字价格的报价")
        quotes.extend(rows)
        summaries.append(summary)
        if rows:
            target_dir = args.output_abundant if len(rows) >= 8 else args.output_dir
            save_item(rows, chemical_name, target_dir)
            _append_csv([summary], args.summary_abundant if len(rows) >= 8 else args.summary, SUMMARY_COLUMNS)
        else:
            failed.append({"chemical_name": chemical_name, "reason": "no_valid_data",
                           "failed_at": time.strftime("%Y-%m-%d %H:%M:%S")})

    write_records(quotes, PPI_QUOTE_COLUMNS, args.quotes_output)
    write_records(summaries, SUMMARY_COLUMNS, args.result_summary)
    if failed:
        _append_csv(failed, args.failed, ["chemical_name", "reason", "failed_at"])
    if Path(args.input).exists():
        fill_stats = fill_price_copy(args.input, args.filled_output, args.col, summaries,
                                     overwrite_existing=args.overwrite_existing)
        log.info("回填统计: %s", fill_stats)
    else:
        log.info("输入文件不存在，跳过回填副本: %s", args.input)
    log.info("完成：报价 %d 条，品种 %d 个", len(quotes), len(summaries))


if __name__ == "__main__":
    main()
