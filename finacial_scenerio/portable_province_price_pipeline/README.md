# 省级化学品价格采集与 PPI 估算工具

这是从原项目中抽出的独立副本，可迁移到其他 Python 项目中使用。流程包括：

1. 从生意社 100ppi 报价中心采集化学品报价。
2. 从报价交货地识别省份并计算省级统计价格。
3. 下载国家统计局 2021-2024 年分省综合 PPI。
4. 用当前报价锚点和省级 PPI 链式指数估算历史省级价格。

## 文件说明

| 文件 | 用途 |
| --- | --- |
| `run_pipeline.py` | 统一运行全部步骤 |
| `get_price_100ppi.py` | 采集生意社报价 |
| `price_fill_common.py` | 价格解析、单位换算和回填公共函数 |
| `aggregate_co2_province_prices.py` | 按目标化学品生成省级价格统计 |
| `aggregate_province_prices.py` | 通用省份识别和省级统计函数 |
| `get_nbs_provincial_ppi.py` | 下载国家统计局分省年度 PPI |
| `estimate_co2_historical_province_prices.py` | 生成历史省级 PPI 调整估算价 |

## 安装

建议使用 Python 3.10 或更高版本。

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 输入文件

将目标清单保存为 `data/chemicals.csv`。唯一必需列是：

```text
chemical_name
```

可选元数据列为：

```text
category, role, source_section, price_query_note
```

参考 `data/chemicals.example.csv`。

## 一键运行

```bash
cp data/chemicals.example.csv data/chemicals.csv
python run_pipeline.py --start-year 2021 --end-year 2024
```

若生意社返回安全检查页，可提供浏览器会话中的 `HW_CHECK`：

```bash
python run_pipeline.py --cookie "HW_CHECK值"
```

## 分步运行

```bash
python get_price_100ppi.py \
  --input data/chemicals.csv \
  --col chemical_name \
  --quotes-output output/100ppi/quotes.csv

python aggregate_co2_province_prices.py \
  --target data/chemicals.csv \
  --quotes output/100ppi/quotes.csv

python get_nbs_provincial_ppi.py \
  --start-year 2021 \
  --end-year 2024 \
  --output output/nbs_provincial_ppi_2021_2024.csv

python estimate_co2_historical_province_prices.py \
  --target data/chemicals.csv \
  --province-stats output/co2_province_prices.csv \
  --details output/co2_province_quotes.csv \
  --ppi output/nbs_provincial_ppi_2021_2024.csv
```

已存在报价和 PPI 文件时，可以只重新统计和估算：

```bash
python run_pipeline.py --skip-scrape --skip-ppi
```

## 输出

主要输出位于 `output/`：

- `100ppi/quotes.csv`：原始报价明细。
- `co2_province_prices.csv`：化学品与省份的中位价、均价、最低价和最高价。
- `co2_province_quotes.csv`：参与统计的去重报价及来源链接。
- `nbs_provincial_ppi_2021_2024.csv`：国家统计局分省综合 PPI。
- `co2_province_prices_2021_2024_ppi_estimated.csv`：历史省级估算结果。
- `co2_province_prices_2021_2024_coverage.csv`：目标化学品覆盖情况。

## 估算口径

- 优先使用同一化学品、同一省份的当前报价统计值。
- 省级无报价时，使用该化学品全国有效报价统计值。
- 完全无报价时保留空值并标记为缺少价格锚点。
- PPI 为国家统计局省级综合工业生产者出厂价格指数，上年等于 100。
- 历史值是 PPI 调整估算值，不是历史实际成交价格。

## 测试

```bash
python -m unittest discover -s tests
```

## 迁移说明

复制整个 `portable_province_price_pipeline/` 目录即可。脚本之间只使用本目录内模块，运行结果默认写入本目录的 `output/`。如果集成到已有项目，可直接导入以下函数：

```python
from aggregate_co2_province_prices import aggregate_quotes, load_target_quotes
from aggregate_province_prices import normalize_province
from estimate_co2_historical_province_prices import build_estimates
from get_nbs_provincial_ppi import fetch_provincial_ppi
```
