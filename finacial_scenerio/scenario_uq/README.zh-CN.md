# D01 经济情景与 LCOP 不确定性

本目录包含江苏、德国 2024 年经济条件下 GAP 和低温电解制 CO 的可复现实验。技术参数、折现率、寿命和厂界固定。模型依据及局限见 [计算方法](methodology.md)。

## 在仓库根目录运行

使用仓库 OpenPyTEA 的 Python 环境，另需 NumPy、Matplotlib 和 PyYAML。本次使用 Python 3.11。脚本按仓库路径加载代码，默认完全离线。读取原提取目录 `outputs/hybrid-api-cli-5paper/D01` 和只读库 `finacial_scenerio/uq/database/economic_scenarios.sqlite`。两个输入必须保留。

```bash
python finacial_scenerio/scenario_uq/run.py
python -m unittest discover -s finacial_scenerio/scenario_uq/tests -v
python finacial_scenerio/scenario_uq/export_reports.py
```

第一步计算全部情景、生成 JSON、NPZ、两张图和 Markdown。第二步复核已生成结果。第三步单独刷新三份 Excel 研究报表，依赖 Codex 本机的 artifact-tool、配套 Python 与电子表格工具目录，路径可以用 `--runtime` 和 `--tools` 指定。计算本身无需这些导出依赖。Linux 图表使用 Noto Sans CJK。报表记录模拟结果，筛选条件或参数变更需重新运行计算并刷新导出。

## 来源与配置

- `../paper_uq` 读取 10 项经济证据并校验来源。D01 子目录保存首次 API 评分及元数据，首次离线运行复制到结果目录。后续优先读取结果目录的评价，证据或提示词指纹不一致时中止。需要重新评价时，使用 `python finacial_scenerio/scenario_uq/run.py --refresh-paper`。此选项会联网并产生费用，需安装 requests 和 python-dotenv。仅读取根目录 .env 的 AICODEMIRROR_API_KEY，向指定 Responses 接口发送必要经济证据，最多两次格式修复。成功时仅更新输出目录的评分文件。重跑前另存要保留的旧结果。
- `config/simulation.yaml` 指定地区、电价档位、汇率、种子和样本数。参数映射、代理评分和迁移规则分别位于其余三个 YAML。当前仅验证 D01 和两个 2024 年情景。拓展地区或年份需核对汇率、指数、价格边界、适用技术范围与报告说明。
- `migration.py` 用精确商品和档位查询库价，处理资本与固定费换算。`sampling.py` 进行联合抽样。`openpytea_runner.py` 使用引擎批量计算和独立年化复核。`comparison.py` 计算解析方差份额。原有数据库、前后端和核心源码保持原状。

## 结果

查看 [比较报告](../../outputs/scenario-uq/D01/report.md) 和 [方式说明](../../outputs/scenario-uq/D01/methodology.md)。每个地区的 project.json 可以单独运行确定性计算。复现 UQ 需使用本目录脚本，独立运行项目不会加载配对样本。

- comparison.json 保存全部实验摘要、成本差、概率、原始缺口、输入文件 SHA-256。
- 各地区 mapping.json 保存每项来源、映射、误差分项、共享编号和 E4 样本分位数。固定费 linked 字段记录随资本变化的年度费用。
- samples.npz 保存 E0 至 E4 两条路线的 LCOP 数组以及 E4 的经济输入。例子中正差表示 GAP 较低。

```python
import numpy as np
with np.load("outputs/scenario-uq/D01/EU-DEU_2024/samples.npz") as draws:
    diff = draws["E4__Electrolysis"] - draws["E4__GAP"]
    print(np.mean(diff > 0), np.percentile(diff, [5, 50, 95]))
```
