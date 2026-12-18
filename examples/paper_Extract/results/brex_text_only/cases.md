# 案例识别报告

来源：MinerU_markdown_ssrn-7757180_2132799560131891200.md
本轮只处理正文文字和图注，未向 API 发送图片。只识别完整路线案例，不提取单一模块比较，也不展开地区和年份经济情景。project.json 保持 OpenPyTEA 项目 schema。路线细节、来源证据和缺失字段保存在同目录 case_manifest.json。当前只识别到路线族层级，不能代表所有具体配置。

## 论文完整路线配置对比

论文报告的完整路线组合数量：24 种预处理—湿法冶金组合；8 种直接火法冶金组合；56 种预处理—火法冶金组合
相关的完整路线比较分析已并入本组，避免为同一批路线重复生成案例。

### 预处理后接湿法冶金

识别状态：members_not_identifiable_from_text
缺失字段：具体兼容技术组合及完整工艺顺序；所选预处理组合及其技术选项；可进行同条件比较的电池化学体系和产能；功能单位；路线专属可销售产品、废物处理、设备、变动投入、资本投入、运营投入和指标值
来源 P0069 行 [201, 202]：Hydrometallurgy comprises pretreatment followed by hydrometallurgical processing; all routes use battery packs as common feedstock, and route-level total capital investment and annual net profit are calculated.
来源 P0095 行 [282, 283]：The system boundary encompasses feedstock processing, product recovery, and associated waste-gas and waste-water treatment.
来源 P0096 行 [284, 285]：In coupled routes, black mass is an intermediate without separate revenue contribution.
来源 P0097 行 [286, 287]：The study spans seven chemistries, three regions, and capacities from 1 to 20 kt/yr; reference capacity is 10 kt/yr.
来源 P0101 行 [298, 299]：Interest rate is 10% and project lifetime is 10 years.
来源 P0108 行 [316, 317]：The assessed set contains 24 pretreatment–hydrometallurgy combinations; the selected pretreatment combination and individual member identities are not enumerated.

### 电池包直接火法冶金

识别状态：members_not_identifiable_from_text
缺失字段：具体兼容技术组合及完整工艺顺序；可进行同条件比较的电池化学体系和产能；功能单位；路线专属可销售产品、废物处理、设备、变动投入、资本投入、运营投入和指标值
来源 P0069 行 [201, 202]：Pyrometallurgy includes direct processing of battery packs as well as processing black mass after pretreatment.
来源 P0084 行 [246, 247]：Pyro includes direct and pretreatment-based routes.
来源 P0095 行 [282, 283]：The system boundary encompasses feedstock processing, product recovery, and associated waste-gas and waste-water treatment.
来源 P0097 行 [286, 287]：The study spans seven chemistries, three regions, and capacities from 1 to 20 kt/yr; reference capacity is 10 kt/yr.
来源 P0101 行 [298, 299]：Interest rate is 10% and project lifetime is 10 years.
来源 P0108 行 [316, 317]：The assessed set contains 8 direct pyrometallurgy combinations; individual member identities are not enumerated.

### 预处理后接黑粉火法冶金

识别状态：members_not_identifiable_from_text
缺失字段：具体兼容技术组合及完整工艺顺序；所选预处理组合及其技术选项；可进行同条件比较的电池化学体系和产能；功能单位；路线专属可销售产品、废物处理、设备、变动投入、资本投入、运营投入和指标值
来源 P0069 行 [201, 202]：Pyrometallurgy includes processing black mass after pretreatment, with battery packs as common feedstock.
来源 P0095 行 [282, 283]：The system boundary encompasses feedstock processing, product recovery, and associated waste-gas and waste-water treatment.
来源 P0096 行 [284, 285]：In coupled routes, black mass is an intermediate without separate revenue contribution.
来源 P0097 行 [286, 287]：The study spans seven chemistries, three regions, and capacities from 1 to 20 kt/yr; reference capacity is 10 kt/yr.
来源 P0101 行 [298, 299]：Interest rate is 10% and project lifetime is 10 years.
来源 P0108 行 [316, 317]：The assessed set contains 56 pretreatment–pyrometallurgy combinations; individual member identities are not enumerated.

## 复核

- 状态：needs_review
- 路线配置完整度：partial
- 待补图：Inspect route flow and technology-code figures to enumerate the 24, 8, and 56 configurations.
