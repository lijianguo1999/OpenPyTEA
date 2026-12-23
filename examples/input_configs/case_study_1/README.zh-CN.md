# Case Study 1：Python notebook 的标准输入

本目录以 [case_study_1.ipynb](../../case_study_1.ipynb) 为数据来源，使用 OpenPyTEA 原生 JSON 格式，适用于 Python 和命令行，主项目也可由 GUI 打开。

这是 Python notebook 的输入快照。上级目录的 `h2_project.json` 来源于 `case_study_1_with_JSON.ipynb`，两者的售价、税率、PSA 模型和更换成本不同；复现 Python notebook 时请使用本目录。

## 文件与运行方式

| 文件 | 内容 |
| --- | --- |
| [project.json](project.json) | 水电解、甲烷热解、蒸汽重整三条路线；成本、现金流、四组敏感性、MP 的 LCOP 龙卷风分析及三路线 Monte Carlo |
| [mp_tornado_npv.json](mp_tornado_npv.json) | MP 的第二组龙卷风分析：NPV、±20%；以及设备直接成本的百分比图 |

原生 JSON 每份配置只支持一个 `tornado` 块，因此将第二组龙卷风分析放在独立的单工厂配置中。补充文件包含同一份 MP 设备与工厂输入，可以直接运行，不依赖主文件的输出。

在仓库根目录运行（已具备 Python 依赖）：

```bash
PYTHONPATH=src python -m openpytea.cli run examples/input_configs/case_study_1/project.json --output-dir outputs/case_study_1
PYTHONPATH=src python -m openpytea.cli run examples/input_configs/case_study_1/mp_tornado_npv.json --output-dir outputs/case_study_1_mp_npv
```

如果已经安装 OpenPyTEA，可以将 `PYTHONPATH=src python -m openpytea.cli` 替换为 `openpytea`。

Python 调用方式：

```python
from openpytea import run_openpytea

results = run_openpytea(
    "examples/input_configs/case_study_1/project.json",
    output_dir="outputs/case_study_1",
)
supplement = run_openpytea(
    "examples/input_configs/case_study_1/mp_tornado_npv.json",
    output_dir="outputs/case_study_1_mp_npv",
)

# 与 notebook 相同的氢气成本达标概率统计
for name, result in results["plants"].items():
    samples = result["monte_carlo"]["metrics"]["LCOP"]
    print(f"{name}: P(LCOH <= 5 USD/kg) = {(samples <= 5).mean():.1%}")
```

主项目的各工厂结果分别保存在独立目录；跨路线敏感性与 Monte Carlo 比较结果保存在 `comparison/`。JSON 工作流将成本图按工厂分别输出，notebook 中三工厂并排的成本图布局不会由该配置自动重建。

## 标准输入结构

```text
project.json
├── project                 项目名称、说明
├── active_plant            GUI 默认工厂索引，从 0 开始
├── plants[]
│   ├── name                路线名称
│   ├── equipment[]         普通设备或含 components 的复合设备
│   └── plant               工厂及经济配置
├── analysis                分析类型、参数、选定路线
└── output                  JSON 和图片输出选项
```

每条路线的 `equipment`、`plant` 可与顶层 `analysis`、`output` 组合成独立的单工厂输入。拆分时应删除分析块中用于多工厂选择的 `plants` 名称列表，并只保留该工厂适用的敏感性参数。

普通设备至少提供 `name`、`process_type`、`category`，并提供 `param` 或 `purchased_cost`。实际建模建议同时明确 `type`、材质及成本年份。复合设备使用 `components` 列表逐项定义子设备。

## 与原 notebook 对齐的关键输入

| 项目 | 本目录输入 |
| --- | --- |
| 工厂顺序 | Water Electrolysis、Methane Pyrolysis、Steam Reforming，与 notebook 比较图一致 |
| 地点 | United States / Gulf Coast |
| 氢气日产量 | 各 50,000 kg/day |
| 氢气售价 | 5 USD/kg |
| 折现率、寿命、利用率 | 0.09、30 年、0.95 |
| 所得税率 | 0.25 |
| 成本调整目标年份 | 显式设为 2024，与 notebook 当前默认值一致 |
| SMR、MP 的 PSA | `CompositeEquipment`：4 台 30 m³ 容器、2,400 ft³ 分子筛、2,200 ft³ 活性炭；`installation: "composite"` |
| 电解厂操作人员 | 14 人，来自 notebook 的 11 个流体工序人员计算 |
| 电解堆初始报价 | 17,194,000 USD，2020 年成本基准，再调整至 2024 年 |
| 电解堆更换 | 第 10、20 年各 23,071,452.532707144 USD，与 notebook 使用的调整后购置价一致 |
| 碳副产品名称 | `solid_carbon`，与敏感性参数名称保持一致 |
| 碳售价及处置费的不确定性 | 两者 `price_uncertainty.std` 均为 0.4 USD/kg |

JSON 中已将 notebook 的表达式求值并保留完整浮点精度。例如 SMR 耗电量为 `(945 / 0.9 + 491 / 0.9) × 24 = 38293.333333333336 kWh/day`。

电解堆更换金额是输入快照中的常数。若修改设备 `target_year`、原始购置价或 CEPCI 数据，应同步更新 `plant.additional_capex_cost`，它不会自动跟随设备购置价变化。

## 单位与字段约定

| 输入 | 单位或约定 |
| --- | --- |
| `plant_products.*.production` | 本案例为 kg/day，主产品 `hydrogen` 保持第一项 |
| `variable_opex_inputs.electricity.consumption` | kWh/day；对应价格 USD/kWh |
| 甲烷、工艺水、碳处置量、CO₂ 排放量 | kg/day；对应价格 USD/kg |
| `cooling_water.consumption` | 按冷却热量计，MJ/day；对应价格 USD/MJ |
| `operator_hourly_rate.rate` | USD/h |
| `interest_rate`、`tax_rate`、`plant_utilization` | 小数比例，0.25 表示 25% |
| `price_uncertainty.std` / `min` / `max` | 与相应单价相同的单位；`std` 是绝对标准差 |
| 设备 `param` | 由具体成本关联式决定；不是统一单位 |

设备参数示例：压缩机和电机为 kW、换热器为 m²、管式固定床反应器为壳体质量 kg、间接流化床为 m³、泵为 L/s。PSA 容器在这里采用体积 m³，吸附剂采用堆积体积 ft³。其他设备应核对成本数据库的 `units` 和匹配关联式。

日消耗量和日产量应为运行日口径，框架再乘 `365 × plant_utilization` 年化。价格和数量必须使用配套单位；框架不自动做单位换算。`CO$_2$_tax` 保留了 notebook 的原始键名，是排放费用项目，与企业所得税 `tax_rate` 不同。

## 分析设置

| 分析 | 参数 | 指标 | 扰动幅度 / 样本量 |
| --- | --- | --- | --- |
| 敏感性 | `interest_rate` | NPV | ±100%，50 点 |
| 敏感性 | `methane_feed` | PBT | ±58%，100 点 |
| 敏感性 | `solid_carbon` | LCOP | ±80%，默认 21 点 |
| 敏感性 | `electricity` | ROI | ±55%，默认 21 点 |
| MP 龙卷风，主文件 | 适用的经济参数 | LCOP | ±50% |
| MP 龙卷风，补充文件 | 适用的经济参数 | NPV | ±20% |
| Monte Carlo | 三条路线分别抽样 | LCOP、NPV、ROI、PBT；绘图选择 LCOP | 每条 100,000 次，批大小 10,000 |

为便于复现，Monte Carlo 增加 `random_seed: 42`；原 notebook 未固定种子，因此不会逐个复现其历史随机样本。输入假设和分布保持一致，使用相同种子时可逐项验证。

主文件的 Monte Carlo 统一传入 `additional_capex: true`。它与 notebook 为水电解设为 `true`、另两条路线使用默认 `false` 的计算等价，因为 SMR、MP 没有配置额外资本支出。全局 `analysis.additional_capex` 保持 `false`，保留敏感性分析的原始默认口径；固定资本图显式使用 `true`。

已配置的电解堆更换费用始终按年份进入现金流，并影响 NPV、IRR 和 LCOP。`additional_capex` 开关控制相关资本统计、ROI 和简单回收期的计算口径，并不删除现金流中的更换事件。LCOP 是税前成本指标。

默认启用 JSON 和 PNG 保存，图片 300 dpi。原 notebook 只画 MP 的经济输入分布；这里相同的 `plot_inputs` 设置作用于所有参与 Monte Carlo 的工厂，因此还会生成另外两条路线的经济输入分布图。

## 验证记录

已使用当前仓库源码完成验证：独立执行原 notebook 的建模单元，再与 JSON 重建结果逐项比较。三条路线的设备、工厂配置和基准结果、四组敏感性及两组龙卷风分析全部一致。为原 notebook 调用补上相同的随机种子 42 后，每条路线 100,000 次抽样的 LCOP、NPV、ROI、PBT 数组也全部通过数值一致性检查（相对容差 `1e-12`、绝对容差 `1e-8`）。

两个 JSON 完整运行并成功输出 13 个 JSON 和 42 张 PNG。验证对象是当前 notebook 代码与当前源码的计算结果，未将 notebook 中历史保存的输出作为基准。

## 复用到其他工艺

复制主项目后，依次修改设备清单、产品与原料日用量、价格及经济假设，再更新分析中的工厂名称和参数名称。如果继续使用补充文件，需同步修改其中的 MP 数据。通用字段说明见 [上级输入指南](../README.zh-CN.md)，完整 API 见 [JSON 工作流文档](../../../docs/user_guide/io_workflow.rst)。
