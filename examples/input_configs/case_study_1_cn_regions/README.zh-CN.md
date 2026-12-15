# Case Study 1：中国地区电价情景测试

以 [原始 project.json](../case_study_1/project.json) 的水电解、甲烷热解、蒸汽重整三条制氢路线为基准，只替换电价，比较各技术在不同地区价格条件下的 LCOP（USD/kg H₂）。原文件保持不变。

这是**地区电量电价测试**，不是完整的中国建厂成本估计。工资、土地费用继续计入模型，沿用共同基准，不作地区调整，也没有删除或设为零。设备、产能、消耗量、甲烷价格、产品与副产品售价、碳排放费用、处置费用、折现率、税率和寿命也沿用原输入。

## 输入和结果

| 文件 | 用途 |
|---|---|
| [project.json](project.json) | 一次运行全部情景：5 地区 × 3 技术，加原始基准 3 工厂，共 18 工厂 |
| [configs/baseline.json](configs/baseline.json) | 原始电价基准，3 条路线 |
| [configs/xinjiang_2024.json](configs/xinjiang_2024.json) | 新疆，3 条路线 |
| [configs/jiangsu_2024.json](configs/jiangsu_2024.json) | 江苏，3 条路线 |
| [configs/henan_2024.json](configs/henan_2024.json) | 河南，3 条路线 |
| [configs/tianjin_2024.json](configs/tianjin_2024.json) | 天津，3 条路线 |
| [configs/shandong_2024.json](configs/shandong_2024.json) | 山东，3 条路线 |
| [source_snapshot.json](source_snapshot.json) | 原工作簿选中行、单位、来源说明、SHA256；可脱离原 Excel 重建输入 |
| [scenario_manifest.json](scenario_manifest.json) | 情景、汇率假设、替换字段及基准 SHA256 |
| [results/comparison.md](results/comparison.md) | LCOP 结果表、相对基准变化及解释 |
| [results/lcop_comparison.png](results/lcop_comparison.png) | 每条技术的地区 LCOP 对比图 |
| [results/lcop_comparison.svg](results/lcop_comparison.svg) | 可缩放对比图 |
| [results/lcop_comparison.json](results/lcop_comparison.json) | 完整精度结果、成本分解、增量和单位 |
| [results/verification.json](results/verification.json) | 执行与数值核对记录 |
| [results/run/](results/run/) | 每个工厂的设备、工厂、分析结果 JSON 及图 |
| [run_scenarios.py](run_scenarios.py) | 情景生成、执行、核对与结果汇总脚本 |

运行时只需选择组合文件或一个地区文件，不需要把它们同时输入。每个地区文件都自包含完整模型。

## 电价选择

来源：`CN_SCENARIO/co2_materials_electricity_2021_2024_completed-allprovience.xlsx`，工作表 `价格汇总`。原文件位置和 SHA256 记录在 `source_snapshot.json` 中，读取未修改工作簿。

选择条件为 2024 年、工商业用电、两部制、电压档包含 110 kV、覆盖全年 366 天。以下是首轮选定的五个地区；并非声称全国只有这五个地区有可用电价。

| 地区 | 原表电压档 | 电价 CNY/kWh | 价格单元格 | 全年覆盖 |
|---|---|---:|---|---|
| 新疆 | 110千伏 | 0.358761499772313 | H3381 | 366 天 |
| 江苏 | 110千伏 | 0.645658738615665 | H3637 | 366 天 |
| 河南 | 110千伏 | 0.651762987150615 | H7441 | 366 天 |
| 天津 | 110千伏-220千伏(不含) | 0.653509006375228 | H1665 | 366 天 |
| 山东 | 110-220千伏以下 | 0.658702823315118 | H2417 | 366 天 |

将各档位按 110 kV 接入的价格条件用于测试。这是统一的价格比较条件，不代表已验证三种不同用电规模工厂均适合这一接入电压；没有新增变电站投资。新疆电解厂和蒸汽重整厂使用同一电价口径，也是控制变量假设。

电价沿用源表的恒定负荷、按时长加权口径；两部制仅含电量电费，**不含需量费或容量费**。源表税费口径未作统一调整，当前也没有追加税费修正。全年覆盖不等于工厂实际采购合同或实际负荷加权电价。

## 换算与模型口径

- 假设测试汇率 **1 USD = 7.20 CNY**。它不是从表中提取的历史年度汇率。转换为 `USD/kWh = CNY/kWh / 7.20` 后填入 `plant.variable_opex_inputs.electricity.price`。
- 计算继续使用 USD；不改变 `currency` 或 `exchange_rate`，因此没有重复换算基准设备和工资。结果 JSON 另给出按该假设汇率折算的 CNY/kg H₂，仅用于显示。
- 2024 年电价作为项目寿命内不变的实际价格情景，不是未来电价预测。原始设备成本调整至 2024 年，使用原始投产安排与设备更换计划。
- `country: United States`、`region: Gulf Coast` 保留原始资本估算口径，不代表情景所在地。地区由工厂名称和 manifest 标识；本轮没有应用“中国国产/进口设备”因子。
- 所有工厂的 `equipment` 和 `plant` 中，除名称及电价以外的字段与原始对应技术完全相同。各地区与基准按同一框架版本计算。
- 工资与土地参数相同；原始固定运营费用中的专利、销售、研发费用按成本比例计提，会随电费变化，因此总固定运营费用并非必须完全相等。
- LCOP 为税前、扣除副产品收入后的主产品成本。甲烷热解保留原碳副产品价格和碳处置费用。

## 本轮未替换的价格

基准原料名为 `methane_feed`。情景表有天然气估算，但缺少甲烷价格锚点；天然气的纯度、组成和供应状态与甲烷未建立等价关系，因此不强行替换。水、冷却水、氢气、固体碳、碳处置和 CO₂ 费用均保留基准。

PSA 中的分子筛、活性炭是设备投资的一部分，原关联式使用体积等口径；没有将表中材料公斤单价直接替换为设备购置成本。此轮没有使用化学品的 PPI 回推价格。

## 分析范围

启用 `levelized_cost` 与 `variable_opex` 的数据和图片输出。执行器仍计算并导出工厂基本经济指标，但此次报告以 LCOP 为主，不将其财务指标解释为中国地区盈利预测。

敏感性、龙卷风、蒙特卡罗显式关闭。原始不确定性字段保留用于基础数据一致性检查，尚未按中国情景重新校准；后续若启用蒙特卡罗，应另行配置地区价格分布和项目级不确定性。

## 运行

在仓库根目录，已安装依赖时：

```bash
PYTHONPATH=src python -m openpytea.cli run examples/input_configs/case_study_1_cn_regions/project.json -o examples/input_configs/case_study_1_cn_regions/results/run
```

单独运行新疆情景：

```bash
PYTHONPATH=src python -m openpytea.cli run examples/input_configs/case_study_1_cn_regions/configs/xinjiang_2024.json -o outputs/case_study_1_xinjiang
```

生成全部原生输入（默认从保存的源数据快照读取，无需原 Excel）：

```bash
python examples/input_configs/case_study_1_cn_regions/run_scenarios.py build --cny-per-usd 7.2
```

一次运行组合配置、执行独立地区核对并重新生成对比表和图：

```bash
python examples/input_configs/case_study_1_cn_regions/run_scenarios.py run
```

本环境实际验证使用 `/home/lijianguo/anaconda3/bin/python`。生成脚本仅在重新读取 Excel 时需要 `openpyxl`；运行与汇总需要 OpenPyTEA 的 Python 依赖和 Matplotlib。脚本自动设置仓库源码路径，普通原生配置也可直接用 `openpytea run` 执行。

重新提取源工作簿时，在 `build` 后加入 `--workbook /实际路径/文件.xlsx`。更新汇率或输入后必须重新 `build` 和 `run`，历史结果不会自动刷新。

## 验证方法

组合配置的 18 个工厂及 6 个独立文件均通过实际 CLI 运行。独立运行的临时重复输出自动清理，正式逐工厂输出保存在 `results/run/`。核对内容包括：

1. 原输入 SHA256 未变；模型只修改名称和电价。
2. 电价换算正确；独立配置与组合配置 LCOP 一致。
3. LCOP 成本分项相加等于总 LCOP，全部结果有限。
4. 资本成本、工资和土地成本保持一致；电价升高时同一技术 LCOP 升高。
5. 独立核算电费变化及其引起的间接费用变化，按原投产安排折现后与实际 LCOP 差值比较。

第 5 项使用该基准的专利、销售、研发比例之和 7%。年度间接费用增量为年度电费增量的 `0.07 / 0.93`；变动费用跟随生产爬坡、固定费用从投产起全额计入，分别折现。这项核对没有用简化的“耗电量 × 电价差”替代框架结果。
