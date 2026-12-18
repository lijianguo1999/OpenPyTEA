# D01 批量结果分析

在线入口在 frontend-paper 的 Project 和 Paper analysis 页面，点击「D01 区域成本分析」。新标签页使用独立路由 `/?batch=D01`，不会更改原项目或调用模型。默认使用新的 2024 年结果。可在 2021 至 2024 年中选择一个年份。切换时保留当前视图与筛选，清空对比清单。每年只展示该年的预计算结果。年度离线工作台固定为下载时所选年份。

## 年度结果与复现

运行时使用仓库根目录。年度计算默认离线读取三组已校验的 API 决策缓存。保留纸面证据、经济库和前端依赖，安装要求见下文。

```bash
bash finacial_scenerio/result_analysis/annual.sh
# 只更新一个年份
bash finacial_scenerio/result_analysis/annual.sh 2022
```

每个年份独立运行 batch、collect、report、export_reports、build-dashboard 和 package_results。可设置 WORKERS，默认 4。每步通过 D01_YEAR 指定目标年份。产物位于 `outputs/scenario-uq-annual/D01/<年份>/`，每年包括 HTML、报告、方法、11 组图、4 本 Excel、ZIP、审计记录和独立样本。ZIP 不含原始抽样。原示例目录及数据库保留。

- 代理库 `finacial_scenerio/proxy/database/economic_proxies.sqlite` 的 economic_proxies 表保存 D01 规格的 B 类价格，以目标年份、地区、商品和规格为键。每条含美元基准、原始来源 ID、系谱目标、对数标准差、分位数及完整 audit。年度 calibration 表保留候选价格和留一误差。重复价格没有地区识别力，欧洲 CO₂ 的 validation_error 留空。其他论文复用前需核对规格与计价边界。原始情景库只读。
- API 建议可在 `finacial_scenerio/proxy/api_cache/` 逐条审查。三个缓存分别处理中国缺电价、欧洲缺电价和欧洲缺物料。模型输入限地区目录、年份、规格和候选代码。模型可从可用地区、同年中位价及可选的物料论文迁移中选择，建议 G 和 S。数据库决定价格，本地规则确定校准、UQ 与计算。程序检查完整键集、候选在适用年份的可用性、评分、商品和单位。校验不能证明地区经济相似。未核实的理由均保留待复核标记。
- 如需重新向指定模型请求建议，运行 `python -B finacial_scenerio/result_analysis/refresh_proxy.py CN`，另两组为 EU 和 materials。这是显式联网操作，使用根目录 .env 中的 AICODEMIRROR_API_KEY，会替换对应缓存。刷新后重跑年度任务，价格与 LCOP 都不由 API 生成。
- 年度结果库为 `database/lcop_results_<年份>.sqlite`。GET `/api/batch-results/d01?year=2024` 返回所选年份，支持 status=primary、proxy、exploratory、missing。详情和下载同样带 year，例如 `/api/batch-results/d01/regions/CN-YN?year=2024`、`/api/batch-results/d01/export/archive?year=2024`。省略 year 仅为兼容旧版 2024 接口。

## 查看结果

默认显示主排名和 GAP。切换分组查看代理估算或缺口。地图点击地区查看来源、E4 单价区间及确定性成本变化。两条路线同时展示时，地图优先显示 GAP，图头写明实际路线。切换地图视窗不改变全球筛选范围。使用顶部地区筛选限制全部图表。在情景明细勾选最多八组后可跨筛选对比，配对差始终在同地区两条路线之间计算。E0 重复固定值作为对照。E4 的参数贡献将跨物料 PPI 单列，和来源分解是同一方差的两种划分。年度分组与方法见当年目录中的 methodology.md。[原方法](methodology.md)仅适用于旧版 2024 示例。

## 旧版 2024 样例的重建与服务启动

在仓库根目录运行。Python 需要本仓库 OpenPyTEA 的依赖、PyYAML、NumPy、Matplotlib。中文图使用 Noto Sans CJK。需要保留原提取目录、区域 SQLite 与 paper_uq/D01 评分缓存。各命令按顺序执行。首次完整构建后，单独运行网页不需要导出工具。

```bash
python finacial_scenerio/result_analysis/batch.py --workers 4
python finacial_scenerio/result_analysis/collect.py
python finacial_scenerio/result_analysis/report.py
python finacial_scenerio/result_analysis/export_reports.py
cd frontend-paper
npm ci
node build-dashboard.mjs
npm run build
cd ..
python -m pip install -r backend-paper/requirements.txt
PAPER_FRONTEND_PORT=5196 bash frontend-paper/dev.sh
```

- 计算器按输入 SHA-256 与每个地区的项目、参数、结果和样本校验和续算，重复运行只重试未完成或校验失败的地区。强制重算用 `--force`。不要同时启动两个写入同一批次的任务。输出位于 outputs/scenario-uq-batch/D01/2024，失败及缺口在 failed_scenarios.json，日志在 logs。原测试目录 outputs/scenario-uq/D01 保留用于回归。
- collect.py 复核逐地区配对、样本分位数、成本加总及两种 Shapley 贡献，替换独立的 database/lcop_results.sqlite。网页和 API 只使用轻量分档及摘要。原始样本按地区保存在 samples/*.npz，命名如 E4__GAP、E4__Electrolysis 和 GAP__electricity_kWh。
- export_reports.py 依赖本地 Codex artifact-tool 运行环境与电子表格工具，可通过 --runtime、--tools 配置。build-dashboard.mjs 在导出后内嵌数据、工作簿和 Markdown。单独下载的 Markdown 使用相对图片路径，完整图文请保留 figures 和 excel 同级目录或解压资料包。
- 两个简化底图已经随页面保存。需要重新制作时按方法页链接下载 china.json 和 countries.zip，在含 pyshp 和 Shapely 的环境执行 `python finacial_scenerio/result_analysis/boundaries.py 下载目录`。
- 后端 GET /api/batch-results/d01 提供 82 个地区摘要和详情，可指定 status=primary、proxy 或 missing。GET /api/batch-results/d01/regions/CN-JS 获取单地区结果。GET /api/batch-results/d01/export/report 等按白名单提供文件。数据接口读取独立库，下载还需要输出目录。若只复制 Git 仓库，需另行保留被忽略的 outputs 文件。

## 测试

```bash
python -m unittest discover -s finacial_scenerio/result_analysis/tests -v
python -m unittest discover -s finacial_scenerio/scenario_uq/tests -v
PYTHONPATH=src:backend python -m unittest discover -s backend/tests -p test_batch_results.py -v
cd frontend-paper
npm install --prefix tests/paper
node tests/paper/batch.mjs
```

结果测试使用 openpyxl 读回工作簿。浏览器测试需要 Playwright 和 Chromium，支持 CHROME 指定浏览器路径，BATCH_URL 指定服务地址。默认测试端口 5196。测试同时访问在线和离线页面。
