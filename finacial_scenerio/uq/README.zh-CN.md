# 区域经济情景数据库与价格不确定性

本模块独立读取中欧正式工作簿，输出 [SQLite](database/economic_scenarios.sqlite)、[Excel 快照](database/economic_scenarios_uq.xlsx) 和 [构建清单](database/manifest.json)。原始工作簿、现有网页、后端、论文提取和 OpenPyTEA 核心保持原样。Excel 用于查阅，修改其中的数字不会写回数据库。

## 先看数据的适用范围

当前快照覆盖 2021—2024 年的 82 个地区、328 个地区年度组合，60 个有报价的标准物料或能源 ID，共 13,834 条可用记录。空白单元格不当作零，某地区存在也不意味着拥有特定物料或用电档位。

- 12,994 条仅使用讨论阶段的工程先验。840 条为混合赋值，含 560 条中国化学品全国代理和 280 条缺月电价及其年度回推。没有任何记录获得全部误差的独立实证校准。
- Excel 的“维度待定”表示至少一个维度无法从来源判断。未知项保留空值，未计入当前方差，可能低估实际风险。规格、运输、税费、真实负荷与工厂合同仍需在使用时核实。
- 分布描述给定口径的价格估算误差，未模拟未来逐年市场波动。P5–P95 是模型的中央区间，尚未证明具有 90% 的样本外覆盖率。
- 详细结果见[数据质量](reports/data_quality_report.md)、[边际分布](reports/uncertainty_report.md)、[交叉验证](reports/validation_report.md) 和 [D01 实测](reports/d01.md)。

## 使用

从仓库根目录进入本目录。Python 3.11+，构建依赖见 requirements.txt。只读查询和转换仅使用标准库。示例验证需仓库的 OpenPyTEA 运行环境及原 D01 项目。

```bash
cd finacial_scenerio/uq
export PYTHONPATH=src:../../src
python build_database.py
python -m unittest discover -s tests -v
python examples/validate_d01.py
```

构建先在本目录下的临时目录计算，完成一致性检查后替换同名输出。默认同时更新 Excel 并逐格与 SQLite 比较。使用 `--sqlite-only` 会保留旧 Excel，修改设置后请运行完整构建并重新执行案例验证。测试按本次数据库版本和默认配置设置回归值。重新校准或更新源数据后需要复核这些基准。

```python
from economic_uq import EconomicDatabase, OpenPyTEAAdapter

with EconomicDatabase("database/economic_scenarios.sqlite") as db:
    tariffs = db.get_scenario("CN-JS", 2024, "electricity")
    print([(t.price_id, t.details["variant"], t.value) for t in tariffs])
    de = db.get_price("EU-DEU", 2024, "electricity", variant="IG")
    p = db.get_price("CN-JS", 2024, "carbon_dioxide_liquid")
    print(p.uncertainty, db.source(p.price_id)["raw"])
    config, audit = OpenPyTEAAdapter(db).convert(
        p, currency="USD", unit="kg", fx={"CNY": 1/7.2}
    )
    print(config, audit)
```

`get_scenario(region, year)` 返回全部候选。地区也支持工作簿中文名。中国使用 CN 加省级代码，欧洲使用 EU 加工作簿地区代码，包括非欧盟地区。物料可按标准 ID 或标准名称查询。多档电价必须通过 variant 或 price_id 消歧，缺值或不唯一时 get_price 抛出 LookupError。液态 CO₂ 与欧洲 CO₂ 模型保持不同 ID，不能自动视作同规格。中国天然气按质量计，欧洲按能量计，未提供热值时不可直接换算。

适配器的 `to_price_config` 只返回配置，`convert` 还返回来源和换算记录。将配置更新到已经确认的 variable_opex_inputs 对应流股，保留原消耗量。汇率表示每单位原币对应的美元，欧洲默认读取情景总表 F 列，中国跨币种时需显式提供。示例 7.2 仅用于复现 D01。使用固定换算系数 k 时，价格乘 k，对数位置增加 ln(k)，对数标准差不变。禁止不兼容单位。

## 四类系谱矩阵

修改 [评分表](config/pedigree_matrix.yaml)、[GSD 先验](config/pedigree_factors.yaml)、[物料和省份](config/commodity_mapping.yaml)、[回测门槛](config/calibration_models.yaml) 或 [分布口径](config/distribution_rules.yaml) 后重建。评分 1 至 5 分别代表从较强到较弱的证据。R 表示可靠性，C 表示完整性，T 表示时间代表性，G 表示地理代表性，S 表示规格，B 表示计价边界。空值表示未知或待动态判断。固定分见 YAML，动态项由 uncertainty.py 按以下规则覆盖。

| 矩阵 | 动态评分及证据 |
|---|---|
| PM-01 中国化学品 | 平台报价 R=3。供应商至少 10、5、2 家及仅 1 家时 C 依次为 1、2、3、4。单规格 S=2，混合规格 S=4。省级和全国代理的 G 分别为 1 和 4。T 从真实采集时间计算，B 未定。 |
| PM-02 中欧电力及欧洲天然气 | 中国电价 C 按 100%、至少 90%、75%、50% 及更低依次给 1–5 分，T 相对 2024 年。欧洲电价保留半年记录，有原始标识时 R 从 1 调至 2。档位代表性仅针对报表，实际工厂需再核对。 |
| PM-03 欧洲进口分类代理 | 保留 HS6 和交易限制。基准假设为同年同国，规格与边界各 4 分，供应样本完整性未知。 |
| PM-04 指数和外部模型 | 指数估算逐行关联基准年、地区及分类。区域代理 G=4，同国 G=1，同国较宽分类 S=5。外部 H₂、CO₂ 只为模型来源 R 赋先验，其他未知。 |

时间差 0、1、2–3、4–5、超过 5 年对应 T 的 1–5 分。所有打分和 GSD 因子均为可调整研究假设，未照搬其他行业的统计系数。当前文件没有独立交易样本的完整分布，未把最低、最高报价当作三角分布边界。

## 回测与赋值

1. 中国化学品以 2024 归一锚点为每省唯一参考。每次留出一省，以其余省份的 H 列价格按报价数量加权估算。重复年度不扩充样本。至少 6 省时，对该物料的全国代理行以综合残差替代 C、G、S，避免重复叠加。该试验包含样本和规格组成差异，不能视为纯地理效应。仅有甘肃省级锚点的 CO₂ 不满足门槛。
2. 中国电价合并正式工作簿的补充电价计算和辅助工作簿 regional_electricity_2021_2024.xlsx 的时段记录。按地区、用电类别、制度和电压分组，49 条完整序列覆盖 7 个适用地区。重现 12 种缺月组合，比较完整全年均价和保留天数均价。至少 3 个地区时替代 C。应用到历史回推时仍保留 T。分档序列之间可能相关。
3. 欧洲电价每年留出一个地区，以本地 IF 乘其余地区 IG/IF 的中位比例估计 IG。仅诊断，未补写任何缺失价格。原始价格并未经历这一步，不把该误差加给现有电价。
4. 令 e=ln(参考价/预测价)，保存有符号均值、平均绝对百分误差及其中位数。采用 sqrt(mean(e²)) 表示保留原始中心的误差尺度，包含偏差，区别于去均值标准差。回测小样本和阈值仅供探索。中国 PPI 回推尚缺独立历史验证，欧洲指数表的 MAPE 快照不能直接作为对数标准差。

逐条残差分别保存在 [省级代理](calibration/spatial_residuals.csv)、[缺月遮蔽](calibration/temporal_residuals.csv)、[欧洲档位](calibration/tariff_residuals.csv) 中。模型统计见 [JSON](calibration/validation_results.json)。

默认 hybrid 模式以各先验 ln(GSD) 与已替换分项的对数 RMSE 平方和开方得到 σ，假设单条记录内剩余因子独立。prior 模式关闭回测替代。calibrated 模式遇到任何未知维度或剩余先验时标记 unquantified，不自动当成确定值。零值和没有正误差尺度的记录同样保留未量化状态。

当前数据库以正价对数正态分布为主。中国源表 H 列是平均价，即使全国代理标签写中位数，仍与原引擎保持同一取值。J 列中位数另存。欧洲进口与能源按均值解释，指数和专用模型按中位数解释，后两项属于显式建模选择。

- 均值口径 μ=ln(基准价)−σ²/2，中位数口径 μ=ln(基准价)。
- GSD=exp(σ)，CV=sqrt(exp(σ²)−1)，P5 和 P95 为 exp(μ±1.644854σ)。
- OpenPyTEA 使用 dist_id=2、loc=μ、std=σ。适配时显式限定到 0 与 exp(μ+8σ)，避免引擎默认价格窗口截断分布。数据库统计保留未截断理论值。关闭 UQ 时使用 dist_id=1。未量化或不支持的分布请求随机计算会报错。

## 数据表、复核与边界

SQLite 视图 prices 可直接筛选。regions、scenarios 和 commodities 管理地区、年度汇率与物料。economic_prices、data_sources、data_quality、price_uncertainty 和 uncertainty_components 用 price_id 或同值 source_id 关联。原始非空字段存于 raw_json。calibration_models 与 validation_results 存回测统计及明细。database_metadata 和 manifest.json 记录版本、配置与 SHA-256。价格 ID 含原始单元格，工作簿重排后应结合文件版本重新匹配。

共享标识记录共同的全国报价、地区代理、同省年度指数、同档位电价及欧洲基准来源。它是后续联合抽样依据，尚未估计跨项相关系数。当前适配器只生成单项边际分布。多处使用同一电价时，独立调用不能保证同轮价格一致，暂不据此报告地区胜出概率。

[验证脚本](examples/validate_d01.py) 通过仓库现有引擎运行 D01。显式固定资本、固定费率、人工、利率和寿命，逐样本核对单项价格贡献。测试还将 SQLite 逐条与现有目录读取结果比对，在同一运行环境下重建并核对数据库哈希。Excel 模板由 export.mjs 和电子表格工具生成，保存在 config/review_template.zip。常规重建只需 Python，使用模板样式流式填入数据，保存后回读五表全部字段。Excel 的四张明细表支持筛选和冻结表头。

本模块不包含论文自动补价、网页接入、联网采集或多地区联合模拟。更新数据库后，已有案例验证报告需要单独重跑。
