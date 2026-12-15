# Case Study 2：氢气预冷方案比较

本目录将 [case_study_2.ipynb](../../case_study_2.ipynb) 中的四个方案转为 OpenPyTEA 多工厂项目 JSON：SMR best、SMR worst、DMR best 和 DMR worst。设备、数量、物性尺寸、经济参数及每日公用工程消耗均按 notebook 的建模代码整理。

## 运行

在仓库根目录运行：

```bash
PYTHONPATH=src python -m openpytea.cli run examples/input_configs/case_study_2/project.json --output-dir outputs/case_study_2
```

已安装 OpenPyTEA 时可改用 `openpytea run ...`。Python 也可调用：

```python
from openpytea import run_openpytea

results = run_openpytea(
    "examples/input_configs/case_study_2/project.json",
    output_dir="outputs/case_study_2",
)
```

每条路线会输出设备成本、变动运营成本、LCOP 和 Monte Carlo 结果。四条路线各抽样 100,000 次、批大小 1,000；`random_seed: 42` 固定随机序列，原 notebook 没有指定种子，因此不能复刻其先前运行时生成的具体随机样本。

## 输入与假设

`project.json` 的 `plants` 列表中逐条存放设备 `equipment` 和工厂 `plant` 配置，项目级 `analysis` 对所有方案运行。板翅式换热器尺寸为芯体体积 m³；壳管换热器尺寸为换热面积 m²；压缩机与电机尺寸为 kW；闪蒸罐尺寸为容器空质量 kg。电力、制冷剂和冷却水消耗按 notebook 中的日用量录入。

各工厂共享 SMR best 的基准设定：荷兰、9% 利率、20 年寿命、95% 利用率、125,000 kg/day 液氢。液氢在 notebook 中未设置销售价格；该案例进行 LCOP 成本比较，不计算销售收入。SMR worst 和两个 DMR 方案继承基准工厂后替换设备和相应用量，价格与不确定性参数保持继承值。

Notebook 另外计算了比能耗 SEC：SMR 两个方案的用电量除以氢气日产量；DMR 两个方案的总功率除以小时产氢量。SEC 是由原始工艺量派生的指标，框架的通用 JSON 分析目前不自动导出它。JSON 中的设备参数和工厂配置保留了该指标所需数据，可按 notebook 的上述公式另行计算。

JSON 会生成各方案的单独结果和图表。notebook 中的直接成本、变动 OPEX 并排多方案图，以及 LCOP 与 SEC 的双坐标组合图，不属于通用 JSON pipeline 自动生成的图形布局。需要相同布局时，可使用 `results['plants']` 和结果 JSON 自行绘图。
