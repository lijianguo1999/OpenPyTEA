# 论文地区 LCOP 适配回归记录

2026-12-18，使用本地经济情景库、原始提取快照和 OpenPyTEA。详细规则见[地区适配说明](../finacial_scenerio/regional_tea/README.md#成本年份和费用标准化)，年度指数见[FRED 汇率和 CPI-U](../finacial_scenerio/regional_tea/fred_annual.csv)。

## 样本和结果

19 个计算包中有同篇论文的不同版本。原样输入通过数从 16 增至 18。验证包括预检、税前 LCOP、E0–E4 抽样、成本分解和结果分析。前端任务在临时目录重新物化，测试关闭在线商品映射，未重新请求论文提取 API。测试结果未写入正式批次列表。

|来源|原样输入通过数|2024 年试算范围|
|---|---:|---|
|仓库样例 D01、D02-、D04、D05、D06、D09、D10、D11、D12、D13、D18|11/11|江苏、德国|
|前端 D09 三份、D12 一份、D16 一份|5/5|江苏、德国|
|前端 D14 两份|2/2|每份 82 个地区|
|前端 D11 一份|0/1|预检拦截，原样不运行|

每组 100 次抽样，随机种子 42。以下分位数用于核对程序，不作为正式工程估值。代理基年采用发表年前一年，按前后两年内有效指数对数比的总体标准差估算误差。该先验尚未校准，未建模费用不在区间内。情景电价按地区和年份匹配，未叠加论文报价年误差。

## D14 的两种提取表达

两份版本的年产量均为 5,271.768 t，年用电量均为 146,000 MWh。2,400,000 kWh/运行日乘以 1/6 的利用率，与 400,000 kWh/运行日乘以 1 的利用率等价。两份模型的资本和费用配置仍有差异，不能据此合并为同一条结果。

|提取运行 ID 前缀|原始成本年|地区计算采用的基年|费用表达|
|---|---|---|---|
|6fdaf201|2021，系谱说明临时借用发表年|2020|三项加成以绝对金额零覆盖|
|19d0d1d3|0，项目说明标记设备年为占位|2020|三项加成比例为零|

2024 年示例，单位为税前 USD/t 主产品。两份版本在江苏和德国还分别通过了 2021、2022、2023 年的独立试算。

|提取运行 ID 前缀|地区|确定值 E0|综合 E4 P05|P50|P95|
|---|---|---:|---:|---:|---:|
|6fdaf201|江苏|5,130.9|3,886.3|4,865.0|6,852.6|
|6fdaf201|德国|6,879.4|5,882.7|6,751.3|8,099.7|
|19d0d1d3|江苏|5,651.7|4,264.0|5,331.0|7,715.3|
|19d0d1d3|德国|7,400.3|6,225.2|7,227.4|8,813.4|

## D11 旧模型拦截与复算

提取运行 a92a4afd 的 7 条路线采用 2022 年代理基年。电力报价覆盖 1,148/1,148，原模型仍存在物耗数量级错误。以 R01 为例，日产 100 t 乙烯，利用率 0.952，年产 34,748 t。

|投入|原文单位产品投入|旧模型日量|由证据复算的日量|
|---|---:|---:|---:|
|电力|19.0416666667 MWh/t|1,904.17 kWh|1,904,166.67 kWh|
|CO₂|1.66 t/t|166 kg|166,000 kg|
|工艺水|2.57 t/t|257 kg|257,000 kg|

在临时副本中使用原始结构化证据执行 apply_inputs、verify 和地区计算。新的年产量快照为 34,748,000 kg，R01 年耗电量约 661,659.83 MWh。全部 7 条路线在江苏和德国通过，原项目、系谱及历史核验快照保留。旧前端版本仍需生成经重新换算和校验的新版本才能正式提交。

## Pint 换算回归

2026-12-18 在基年与费用适配完成后，再对引入 [Pint 换算](../finacial_scenerio/unit_adapter/README.md) 前后的结果进行配对。原样通过的 18 个包共有 42 条路线。在江苏、德国分别核对 2024 年 E0–E4 的 420 组结果，每组 100 个样本，最大绝对差为 0。这个对照关闭在线映射，未触发新的跨量纲代理。另将两份 D14 扩展至各 82 个地区，全部 18 个包合计计算 244 个路线与地区组合。两份 D14 的 inputs 均为空，使用已有模型日量。运行时长转换由独立测试验证。

- D09 在临时副本中把 4.054 MWh/t 等价表示为 6.081 MW、每运行日 24 小时。两者年购电量均为 48,648 MWh，江苏五组 LCOP 抽样一致。
- D05 用测试替身提供天然气低位热值 13.9 kWh/kg，冻结预检映射后再计算。将相对标准差从 0 改为 20%，江苏按 kg 报价的 E3、E4 样本发生变化，E0、E1、E2 不变。德国按 kWh 报价，五组结果均不变。两地均通过归因回放。代理值仅用于验证算法。
- D01 独立脚本的旧归档按地区分别抽取论文误差。历史测试按当时作用域回放，当前计算保留同篇论文跨地区共享抽样。

## 离线复测

在仓库根目录运行以下命令。自动化测试覆盖代理窗口、越界、分设备换汇、零值和混合费用覆盖、kg 与 t 等价性、日量冲突、抽样及历史回放。部分集成测试依赖本地样例和已登记的历史运行。

```bash
OPENPYTEA_DISABLE_API_MAPPING=1 PYTHONPATH=backend python -m unittest \
  finacial_scenerio.unit_adapter.test_units \
  finacial_scenerio.regional_tea.test_normalization \
  finacial_scenerio.regional_tea.test_regional \
  finacial_scenerio.regional_tea.test_economics \
  finacial_scenerio.regional_tea.test_analysis \
  backend.tests.test_regional_tea backend.tests.test_regional_analysis backend.tests.test_batch_results
OPENPYTEA_DISABLE_API_MAPPING=1 PYTHONPATH=src:backend-paper:backend python -m unittest discover -s backend-paper -p test_paper.py
python -m unittest discover -s finacial_scenerio/uq/tests
python -m unittest discover -s finacial_scenerio/scenario_uq/tests
```
