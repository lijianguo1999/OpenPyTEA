# OpenPyTEA 标准输入说明

本目录采用 OpenPyTEA 原生 JSON 配置格式。可将它作为其他工艺的输入模板；这里的数值属于制氢案例，不能作为所有工艺的默认假设。JSON 文件不支持注释，字段解释和单位集中写在本说明中。

## 可直接使用的文件

| 文件 | 用途 | 来源 |
| --- | --- | --- |
| [smr_combined.json](smr_combined.json) | 已有的单工厂完整输入，适合复制后替换成自己的工艺 | SMR 设备、工厂与 `analysis-1.json` 的合并配置 |
| [h2_project.json](h2_project.json) | 三条制氢路线的统一项目输入，支持逐工厂分析及路线比较 | `case_study_1_with_JSON.ipynb` 最后的多工厂项目示例 |
| [case_study_1/project.json](case_study_1/project.json) | Python notebook 的标准输入，保留复合 PSA、25% 税率和 5 USD/kg 氢价 | `case_study_1.ipynb`；详见[专用说明](case_study_1/README.zh-CN.md)及补充分析配置 |
| [case_study_2/project.json](case_study_2/project.json) | 四种氢气预冷方案的 SMR/DMR 成本与 Monte Carlo 比较 | `case_study_2.ipynb`；详见[专用说明](case_study_2/README.zh-CN.md) |
| [case_study_3/project.json](case_study_3/project.json) | 地热热泵与发电项目，含额外资本和财务分析 | `case_study_3.ipynb`；详见[专用说明](case_study_3/README.zh-CN.md) |

`h2_project.json` 按 `case_study_1_with_JSON.ipynb` 的案例设置整理。若要复现三个 Python notebook，请分别使用 `case_study_1/`、`case_study_2/`、`case_study_3/` 子目录；各目录的专用说明记录对应输入、分析设置和与 notebook 图表布局的差异。

`h2_project.json` 包含蒸汽甲烷重整（SMR，14 项设备）、甲烷热解（MP，13 项设备）和水电解（WE，3 项设备）。设备与工厂数据逐项保留自 `smr_*`、`mp_*`、`we_*` 原始 JSON。分析配置沿用 notebook 最后的多工厂示例：LCOP、两组敏感性分析及每条路线 20,000 次 Monte Carlo 抽样；增加 `random_seed: 42` 便于同环境复现。它不是前面各路线 100,000 次抽样、全部图表设置的逐项合并。

## 输入结构

单工厂的顶层结构为：

```text
config.json
├── equipment: 数组，设备清单
├── plant: 对象，工厂、物料、公用工程和经济假设
├── analysis: 对象，分析开关与参数
└── output: 对象，结果保存设置（可选）
```

`run_openpytea()` 的单工厂输入要求存在 `equipment`、`plant`、`analysis` 三个键；不执行附加分析时可以使用 `"analysis": {}`。

多工厂项目使用以下结构。`plants` 必须是非空数组，每个条目必须包含 `equipment` 和 `plant`，其内部字段与单工厂格式相同：

```text
h2_project.json
├── project: 项目名称与描述（可选，供 GUI 展示）
├── active_plant: GUI 默认打开的工厂索引（可选，从 0 开始）
├── plants: 数组
│   └── 每个条目包含 name、equipment、plant
├── analysis: 各工厂共享的分析配置（可选）
└── output: 各工厂共享的保存设置（可选）
```

建议将每个条目的 `name` 与 `plant.plant_name` 保持一致，并使工厂名称唯一。敏感性、龙卷风和 Monte Carlo 配置中的 `plants` 使用工厂名称引用路线；列出多条路线时会生成比较结果。

## 设备输入 `equipment`

下表针对普通设备；复合设备还支持 `components`，详见 [JSON 工作流指南](../../docs/user_guide/io_workflow.rst)。

| 字段 | 要求 | 含义 |
| --- | --- | --- |
| `name` | 必填 | 设备名称或位号 |
| `process_type` | 必填 | 用于安装成本等计算的工艺类型，如 `Fluids`、`Mixed`、`Electrical` |
| `category` | 必填 | 设备类别，应与成本库匹配 |
| `type` | 建议明确填写 | 具体设备类型，用于选择成本关联式 |
| `param` | 与 `purchased_cost` 至少提供一个 | 设备尺寸或能力，单位取决于所选关联式 |
| `material` | 可选 | 材质；省略时按匹配关联式的默认材质处理 |
| `purchased_cost` | 已知购置价时填写 | 人工指定购置成本，本案例使用 USD；提供后覆盖关联式购置成本估算 |
| `cost_year` | 手工报价时建议明确填写 | 购置成本对应年份，如 1994 或 2020 |
| `target_year` | 可选，当前读取器默认 2024 | CEPCI 调整的目标年份，正式研究建议明确填写 |
| `num_units` | 可选 | 设备数量；涉及多台设备时需核对单台参数与总量 |

不要把所有 `param` 都解释为功率或体积。当前成本库中，本案例涉及：

| 设备类型 | `param` 的物理意义及单位 |
| --- | --- |
| `Compressor, centrifugal` | 驱动功率，kW |
| `Totally enclosed motor` | 轴功率，kW |
| `U-tube shell & tube` | 换热面积，m² |
| `Tubular fixed bed` | 壳体质量，kg |
| `Indirect fluidized-bed` | 体积，m³ |
| `Single-stage centrifugal`（泵） | 体积流量，L/s |
| `Gas multi-cyclone` | 气体体积流量，m³/s |

其他设备应核对 [cost_correlations.csv](../../src/openpytea/data/cost_correlations.csv) 对应记录的 `units`、适用范围和来源。同名类型可能存在多条关联式。例如炉子的单位不能仅凭名称推断。PSA、电解堆和 BOP 在本 JSON 案例中采用手工购置成本；其 `param` 不作为关联式购置成本的依据。

## 工厂输入 `plant`

框架为很多字段提供默认值。以下是为保证研究含义明确而建议显式提供的输入，不代表全部都是读取器强制必填项。

| 字段 | 含义及本案例值 |
| --- | --- |
| `plant_name` | 工厂名称 |
| `process_type` | 工厂整体工艺类型，影响成本因子与人员估计 |
| `country`、`region` | 地点，本案例为 `United States` / `Gulf Coast` |
| `interest_rate` | 折现率，`0.09` 表示 9% |
| `project_lifetime` | 项目寿命，30 年 |
| `plant_utilization` | 利用率，`0.95` 表示 95% |
| `tax_rate` | 所得税率；本案例原始 JSON 未填写，当前默认 0 |
| `operator_hourly_rate.rate` | 操作人员工资，38.11 USD/h |
| `operators_hired` | 可选，显式指定操作人员数量；水电解案例为 14 |
| `plant_products` | 产品名称映射到日产量 `production`、售价 `price` 等 |
| `variable_opex_inputs` | 原料、公用工程、排放或处置费用项目，包含日用量 `consumption` 和单价 `price` |
| `additional_capex_cost`、`additional_capex_years` | 额外资本支出的金额及发生年份，使用相同的事件名称关联 |

单位约定：

| 项目 | `production` / `consumption` 单位 | `price` 单位 |
| --- | --- | --- |
| 氢气、碳产品 | kg/day | USD/kg |
| 甲烷、工艺水、碳处置量 | kg/day | USD/kg |
| 电力 | kWh/day | USD/kWh |
| `cooling_water` | 本案例按冷却热量计，MJ/day | USD/MJ |
| `CO2_tax` | kg CO₂/day | USD/kg CO₂ |

框架按 `日用量 × 单价 × 365 × plant_utilization` 计算年度变动成本；产品收入采用同样的年化方式。因此，不要将年用量直接填入，也不要在日用量里提前重复乘利用率。其他工艺可以采用不同计量单位，但数量与单价必须匹配，框架不自动换算单位。

`plant_products` 的第一个产品被作为主产品，影响 LCOP 的计算对象。本案例把 `hydrogen` 放在第一项；新增副产品时应保留主产品顺序。

水电解输入保留了第 10、20 年各 17,194,000 USD 的电解堆更换费用。现金流会在对应年份计入这些费用，因此现金流派生的 NPV、IRR 和 LCOP 也包含它们。所整理的项目沿用 JSON notebook 的设置，`analysis.additional_capex` 未设置，默认 `false`；这个开关控制支持它的资本统计、ROI 和简单回收期计算口径，并不是从现金流中删除更换费用的总开关。若要在这些统计中也纳入额外资本支出，可设置 `"additional_capex": true`，并检查各分析 `args` 中是否有覆盖设置。

## 分析与不确定性

每个分析通过 `run` 开关启用，`args` 传入对应分析函数。可用分析包括 `direct_costs`、`fixed_capital`、`fixed_opex`、`variable_opex`、`levelized_cost`、`cash_flow`、`sensitivity`、`tornado`、`monte_carlo`。

价格不确定性使用条目内的 `price_uncertainty`，工资使用 `rate_uncertainty`，消耗量和产量分别使用 `consumption_uncertainty`、`production_uncertainty`。常用参数 `std`、`min`、`max` 与对应变量使用相同单位，`std` 不是相对百分比。项目级不确定性使用 `plant.project_uncertainties`；省略该字段并不意味着所有经济参数固定，部分项目参数会使用内置分布。

敏感性参数 `electricity` 表示电价，`electricity.consumption` 表示耗电量。`plus_minus_value: 0.5` 表示上下浮动 50%。水电解没有 `methane_feed`：其单路线分析跳过该参数，多路线比较中显示不随甲烷价格变化的曲线。

`output.save_json` 和 `output.save_plots` 控制保存，`plot_format`、`dpi` 控制图片格式和分辨率。

## 运行方法

安装 OpenPyTEA 后，在仓库根目录运行：

```bash
openpytea run examples/input_configs/h2_project.json --output-dir outputs/h2_project
```

直接使用当前仓库源码（已有依赖、尚未安装包）时：

```bash
PYTHONPATH=src python -m openpytea.cli run examples/input_configs/h2_project.json --output-dir outputs/h2_project
```

也可以通过 Python 调用：

```python
from openpytea import run_openpytea

results = run_openpytea(
    "examples/input_configs/h2_project.json",
    output_dir="outputs/h2_project",
)
```

结果按工厂分目录，路线比较结果位于 `comparison/`。只计算单个工厂时，复制 `smr_combined.json` 并修改设备、工厂和分析参数，再将命令中的输入路径替换成该文件。

这些文件固定了输入结构和案例数据。项目仍使用当前版本内置的成本关联式、CEPCI、安装因子及部分财务默认值；用于正式研究时应记录软件版本，并显式补齐研究采用的年份、税率与成本假设。
