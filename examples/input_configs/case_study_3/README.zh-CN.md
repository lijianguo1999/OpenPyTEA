# Case Study 3：地热供热与发电

本目录将 [case_study_3.ipynb](../../case_study_3.ipynb) 整理为可运行的多工厂项目 JSON，包含 Heat pump 和 Power plant 两条路线，保留设备、运营参数、额外资本支出及分析设置。

## 运行

在仓库根目录运行：

```bash
PYTHONPATH=src python -m openpytea.cli run examples/input_configs/case_study_3/project.json --output-dir outputs/case_study_3
```

已安装 OpenPyTEA 时可改用 `openpytea run ...`。Python 也可调用：

```python
from openpytea import run_openpytea

results = run_openpytea(
    "examples/input_configs/case_study_3/project.json",
    output_dir="outputs/case_study_3",
)
```

## 输入与假设

`plants` 中分别保存每条路线的设备和工厂配置。换热器尺寸按 notebook 输入的 m² 使用；压缩机、泵及膨胀机参数按 kW 使用。混合器、潜水泵、分离器、过滤器等采用 notebook 给定的手工购置成本。notebook 对部分购买价直接乘 1.17 的估算值在 JSON 中保留为数值；未给出基准年份的价格按 notebook 假定的 2024 年录入。

Heat pump 和 Power plant 的基础经济假设为荷兰、83% 利用率、5% 利率、30 年项目期、3 名操作人员和 31 USD/h 工资。热泵产热与电厂发电的日产量、产品售价及电力消耗按 notebook 的表达式求值后写入 JSON。

钻井与完井、集输、勘探等额外资本支出均在第 1 年进入现金流；Power plant 还包含 150 万美元电网接入费用。LCOP、NPV、IRR、PBT 和现金流沿用框架计算方式。主配置全局 `additional_capex` 为 `false`，以匹配 notebook 在 NPV/PBT/IRR/LCOP 中的默认计算；固定资本分析及热价 ROI 敏感性显式启用 `additional_capex: true`，与 notebook 对应调用相同。

Heat pump Monte Carlo 每次抽样 100,000 次，批大小 10,000，增加随机种子 42 以便复现。notebook 未固定种子，具体随机样本会不同，但输入假设和抽样分布一致。

JSON 输出每条工厂各自的固定资本、现金流、LCOP、敏感性、龙卷风和 Monte Carlo 图表。notebook 中将供热和发电两条现金流画在同一张图的布局不会由通用 JSON pipeline 自动重建；可用两个 plant 的结果自行绘制。
