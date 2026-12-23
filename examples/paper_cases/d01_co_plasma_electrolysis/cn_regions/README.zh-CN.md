# D01：地区电价与原料价格的 LCOP 对比

以 Osorio-Tejada et al. (2024)，DOI `10.1039/d4ee00164h` 的等离子体碳床和低温电解制 CO 为例，在 [既有 D01 输入](../project.json) 上替换可匹配的地区价格。两条路线均保持 100 t CO/运行日、340 个运行日/年。

本轮沿用上一次电价测试的五地：新疆、江苏、河南、天津、山东。主情景同时替换**转化段电价、分离段电价、CO₂进料价，以及等离子体路线的活性炭进料价**。另保留仅换电价的对照，以识别新增原料替换的作用。

这是固定论文工厂模型下的条件价格对比。工资、土地及其他固定费用保持原输入；原土地费用为零，工资并非零。没有将全部成本重新本地化，也没有统一重估全部投资年份。

## 文件

| 文件 | 内容 |
|---|---|
| [project.json](project.json) | 主输入：原始基准 2 工厂＋5 地区各 2 工厂，共 12 工厂 |
| [configs/baseline.json](configs/baseline.json) | 原始模型基准 |
| [configs/xinjiang_2024.json](configs/xinjiang_2024.json) | 新疆的两条路线 |
| [configs/jiangsu_2024.json](configs/jiangsu_2024.json) | 江苏的两条路线 |
| [configs/henan_2024.json](configs/henan_2024.json) | 河南的两条路线 |
| [configs/tianjin_2024.json](configs/tianjin_2024.json) | 天津的两条路线 |
| [configs/shandong_2024.json](configs/shandong_2024.json) | 山东的两条路线 |
| [controls/electricity_only.json](controls/electricity_only.json) | 仅换电价的 10 个对照工厂 |
| [scenario_manifest.json](scenario_manifest.json) | 每一项替换前后数值、原始单元格、代理价格假设、未替换原因 |
| [source_snapshot.json](source_snapshot.json) | 选中的源数据行、质量标记、来源说明、工作簿 SHA256 |
| [results/comparison.md](results/comparison.md) | LCOP 总表、与仅电价情景的对照、排序和贡献图 |
| [results/lcop_comparison.json](results/lcop_comparison.json) | 完整精度数值、各替换项的 LCOP 增量 |
| [results/verification.json](results/verification.json) | 实际运行及独立计算核对结果 |
| [results/run/](results/run/) | 主情景逐工厂原生 JSON 与 PNG |
| [results/electricity_only/](results/electricity_only/) | 对照情景逐工厂原生 JSON 与 PNG |
| [run_scenarios.py](run_scenarios.py) | 生成、运行、核对和汇总脚本 |

主项目、单个地区文件和对照文件均为自包含的 OpenPyTEA 原生输入，可以分别运行。主项目不依赖对照文件；对照文件仅用于解释原料替换的影响。

## 为什么这次能够替换活性炭

[论文正文](../../../../论文/cases/D01/D01_CO_等离子体碳床与低温电解_2024_正文.md) 第 201 行明确写明固体碳源为 `Charcoal, Activated, Norit`，单价 450 USD/t。因此，虽然情景表通用“固体碳”项目缺失，但表中的“活性炭”可以作为**有原文依据的价格代理**。

这不等于认定通用报价与 Norit 为同一等级。主情景假设替换报价后碳含量、反应表现、消耗量和设备规模不变；未验证灰分、含水量、粒径、品牌及供货规格。对于采购决策仍需符合论文碳床要求的报价。

## 成本映射与未替换项

| 模型项目 | 原始值 | 本轮处理 | 边界或依据 |
|---|---:|---|---|
| `conversion_electricity.price` | 0.03 USD/kWh | 替换为当地电价 | 与分离段使用同一电价 |
| `separation_electricity.price` | 0.03 USD/kWh | 替换为当地电价 | 不拆成独立地区供电价格 |
| `CO₂_feed.price` | 0.04 USD/kg | 使用表中 CO2／液体二氧化碳价格 | 代理纯 CO₂进料价格，液体与气体供货边界未完全匹配 |
| `solid_carbon_feed.price` | 0.45 USD/kg | 等离子体路线使用活性炭报价 | 原文明确为活性炭；通用品与 Norit 的等级等效性是假设 |
| `deionised_water.price` | 14 USD/m³ | 保留 | 表中去离子水无锚点，不用普通水价替换 |
| `plant_products.CO.price` | 0，占位 | 保留 | 主产品售价不是生产成本且不影响 LCOP；表中 CO 报价的等级、包装、批量不明 |
| KOH | 未计净消耗 | 不新增 | 论文正文第 136 行明确循环利用且不计净消耗；有报价不意味着应增加费用 |
| 催化剂、电极等 | 包含在聚合设备及电堆翻修费用中 | 保留 | 缺少用量或物料清单；不得直接把金属报价替换整套设备，也不能重复计入翻修 |
| 固定投资、工资、土地、维护及其他固定费用 | 论文模型值 | 保留 | 尚无同口径地区数据，符合本轮固定工厂设置要求 |

CO 产品报价已摘录到快照供后续审查，但未套用到收入端；不依据当前输出中的 NPV 等字段作盈利性判断。

## 地区数据和换算

源文件为 `CN_SCENARIO/co2_materials_electricity_2021_2024_completed-allprovience.xlsx`。使用工作表 `价格汇总` 的**平均价**字段，不混用活性炭的均价与中位价。完整原始字段和实际文件位置见快照。

| 地区 | 电量电价 CNY/kWh | CO₂ CNY/kg | 活性炭 CNY/kg | 电价／CO₂／活性炭单元格 |
|---|---:|---:|---:|---|
| 新疆 | 0.358761499772313 | 0.28 | 5.3286 | H3381／H3149／H3261 |
| 江苏 | 0.645658738615665 | 0.28 | 6.5000 | H3637／H3405／H3517 |
| 河南 | 0.651762987150615 | 0.28 | 5.3213 | H7441／H4117／H4229 |
| 天津 | 0.653509006375228 | 0.28 | 5.3286 | H1665／H1433／H1545 |
| 山东 | 0.658702823315118 | 0.28 | 4.5000 | H2417／H2185／H2297 |

- 沿用测试汇率假设 **1 USD = 7.20 CNY**，全部价格除以 7.20 后输入模型；模型继续以 USD 计算。该汇率不是源表提供的实际年度汇率。
- 电价选择 2024 年、工商业用电、两部制、包含 110 kV 的电压档，五地均覆盖 366 天。110 kV 仅为统一价格口径，不代表已验证接网设计，不新增变电站成本。
- 源电价假设恒定负荷，仅含电量电费，不含需量费或容量费；不额外修改源表税费口径。
- **CO₂在五地均使用同一全国报价锚点替代，质量标记为低。** 因而 CO₂替换影响相对基准的数值，但不产生五地之间的 CO₂价差。
- 活性炭在江苏、河南、山东采用省级锚点，其他两地为全国锚点替代。河南质量标记“中”，其余选中活性炭行标记“低”。报价差不代表控制了所有产品规格差异。
- **化学品的2024价格标签由2026年当前报价作归一锚点得到，不是真实2024历史成交价。** 没有用该表构造历史盈利性结论，也没有把五地都当作独立实测市场价。

## 必须保留的假设

1. 液体 CO₂报价代理纯 CO₂气体进料单价。未新增运输、储罐、气化、净化成本和损耗；这是一项有意保留的简化，不能解释为已包含所有到厂供气费用。
2. 通用活性炭与原文 Norit 的价格替换仅改变单价。原物料用量、气体转化率、能耗、产量和资本规模不变。
3. 论文原始投资和固定费用采用2020美元。此次保留这一基准，再替换表中2024标签的价格，**属于条件价格试验，不是统一价格年的2024中国工厂成本**。若要得到后者，应另行统一资本指数、工资、其他费用及汇率口径。
4. 项目寿命内使用恒定情景价格，不作未来价格预测。原论文用的是北欧未来陆上风电 LCOE，本次换为中国工商业电价，变化同时含供电方式差异，不仅是地理位置差异。
5. 原输入的 `United States / Gulf Coast` 保留为资本成本计算基准；情景地理位置记录在工厂名称和 manifest 中，不据此自动应用中国资本地点因子。
6. LCOP 保留现有 OpenPyTEA 的现金流折现时点。论文 UCOP 约 671/962 USD/t，当前框架基准约 649.5/929.2 USD/t；这一年化口径差异已在原 D01 说明中记录，本次不混用两个指标。

## 运行

在仓库根目录运行主情景：

```bash
PYTHONPATH=src python -m openpytea.cli run examples/paper_cases/d01_co_plasma_electrolysis/cn_regions/project.json -o examples/paper_cases/d01_co_plasma_electrolysis/cn_regions/results/run
```

只运行某个地区，把路径替换为 `configs/shandong_2024.json` 等即可。已安装包时也可用 `openpytea run`。

重建输入并执行完整比较：

```bash
python examples/paper_cases/d01_co_plasma_electrolysis/cn_regions/run_scenarios.py build --cny-per-usd 7.2
python examples/paper_cases/d01_co_plasma_electrolysis/cn_regions/run_scenarios.py run
```

`build` 默认读取保存的源数据快照。重新读取原工作簿时加 `--workbook /实际路径/文件.xlsx`；只有此步骤需要 `openpyxl`。本机实际测试使用 `/home/lijianguo/anaconda3/bin/python`。

本轮开启 LCOP 和变动运营费用数据与图表，关闭敏感性、龙卷风和蒙特卡罗。原不确定性参数保留但未按地区价格重新校准，不可直接开启并视为中国情景分布。

本机原生图形字体对 Unicode 下标 `₂` 会给出警告。汇总脚本从已导出的数值重绘变动费用图，仅把 CO₂显示为数学下标；输入键名、结果 JSON 和数值不变。

## 验证

运行包括 12 个主情景工厂、10 个仅电价对照，以及 6 个单独地区/基准配置。核对独立运行和组合运行的 LCOP、汇率换算、资本及固定费用不变、原输入 SHA256 不变、成本分项汇总，以及每项替换的成本增量。

因为该 D01 模型生产与费用均为平坦年度曲线，且固定费用被明确固定，所以本轮可以独立验证：

`ΔLCOP = Σ[日消耗量 / 日CO产量 × (新单价 − 原单价)]`

转化电费、分离电费、CO₂、活性炭的贡献分别记录在结果 JSON 中。该公式仅用于核对当前模型的价格增量，不替代 OpenPyTEA 的完整 LCOP 计算。
