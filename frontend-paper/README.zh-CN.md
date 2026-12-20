# OpenPyTEA 论文提取工作台

在仓库根目录运行 `./frontend-paper/dev.sh`。使用已安装 OpenPyTEA 和 backend-paper/requirements.txt 的 Python 3.11+ 环境，确保已安装并登录本机 Codex CLI。已测试的版本是 0.177.4。若 FastAPI 找不到程序，可以用环境变量 `CODEX_BIN` 指向可执行文件。启动脚本优先使用前端 5191 和后端 8031，后端端口占用时自动选择空闲端口。按终端显示的 Local 地址打开页面。

## 上传和导出

1. 打开 Get Started → Project → Import cases from a paper。选择带文字层的 PDF 或 UTF-8 Markdown。要真实测试 BREX，上传 [示例 PDF](public/paper/ssrn-7757180.pdf)。View offline BREX example 仅打开本地样例。
2. Advanced extraction options 可添加 PDF、Markdown、TXT 或 CSV 补充材料。单文件上限 100 MB，合并提取文本上限 24 万字符。扫描件请先做 OCR。默认自动模式允许标注工程估算，协作模式可以提问，严格模式要求原文或换算。Manual draft 在浏览器编辑。
3. 选择 Start full paper analysis。后端将文献文本、指令及当前对话发送给本机 Codex 配置的服务商。新任务不使用旧论文提取服务。默认提示词见 [modeling.md](../backend-paper/modeling.md)。
4. 在 Cases 查看路线和 LCOP，Evidence 查看证据，Missing inputs 查看估算和校验报告。只有所有路线通过 OpenPyTEA 的固定投资、固定运营成本、可变运营成本和 LCOP 分析，才可用 Export verified project.json 下载当前版本。数值通过计算仍需核对论文依据、工程估算和产品单位。
5. 任务允许取消、失败重试或追加资料后发送消息。更改生成待确认版本，在 Changes 接受或拒绝。手动修改后原始证据保留在上一版。

下载文件可独立运行。

```bash
openpytea run project.json -o results
```

## 在已完成的论文上建立情景

1. 在 [本地工作台](http://127.0.0.1:5191/) 进入「开始论文分析」，从 History 选择已完成并通过计算校验的论文。若有待审核版本或提取问题，先完成审核或答复。
2. 在助手输入修改要求，点「生成情景方案」。例如「新增外购 CO₂，单价 0.255 EUR/kg，用量 17,650 kg/h，采用固定价格」。这是一个假设示例，请按论文核对币种、物耗和采购边界。单路线的常用经济参数和部分 CO₂ 采购指令在本机解析，其他自然语言指令使用 Paper Assistant 已配置的 Responses API，发送修改要求和当前版本的项目摘要。
3. 也可以点击结果右上角「情景修改」，或点击 Parameters 中的投入和经济参数。选择基准版本及路线，可增、删、改变动投入，也可调整折现率、税率、产能利用率和项目寿命。新增投入的名称须包含单位，例如 `CO2_kg`、`electricity_kWh`。日用量按运行日填写，小时流量乘 24。原模型中没有物耗时须自行补齐。
4. 新增实物投入默认优先使用地区价格。只补充缺失项时，未修改的参数沿用原匹配，原先明确固定的价格继续固定。基准计算使用填写的单价。地区计算选「固定价格」只按目标年换汇，选「地区价格」优先匹配当地兼容报价。请在前置检查核对商品、代理及缺价回退。下载的 project.json 只含基准模型，地区定价策略随工作台版本保存。
5. 填写修改依据，点击「预览修改」核对新旧值、单位、年变动费用和风险提示。若原汇总费用已含新增投入，返回编辑并添加一条调减原费用的修改。只有明确假设原费用不含该投入时才可按额外支出计入。政策收入单独核实。无法判断时可取消，原数据不变。
6. 点击「确认并校验」完成基准计算并新增版本。Cases 可查看前后 LCOP、情景依据和版本关系。地区计算保留原有证据和单位检查，检查通过后选择年份并手动点击「确认并重新计算 LCOP」。情景版本不会倒计时启动。

### 地区报价差异检查

预检查按年份分别统计价格组合。各路线使用同样的货币、单位、代理换算及缺价回退规则。报价覆盖率表示可用报价的比例，价格组合数表示实际能区分多少组地区。多条路线共用一组地区时可查看各路线的组合数。

- 绿色表示每条路线均有完整且可区分各地区的报价组合。其他自动启动条件仍然适用。
- 橙色表示存在共享报价、缺价或未匹配项，需要手动启动。
- 红色表示该年只有一组价格，需勾选确认后才能启动。情景版本始终手动启动。

「查看论文补充建议」只引用已提取的证据。功率乘 24 小时仅作连续运行时的日耗参考。需核对回收发电、净购电量、费用是否已计入以及电价单位。新增购电量可能使同一技术路线跨入新的用电档位。系统不会自行改写汇总费用。

## 调用与数据

[Python 调用代码](../backend-paper/codex_cli.py) 用 asyncio 启动 codex exec --json --cd，输入从 stdin 传入，逐行读取事件，同时排空 stderr。通过 -o 读取最终回复，Python 写入正式项目。每轮临时工作目录独立，CLI 使用本机默认沙盒设置，禁用 shell、插件和网页搜索。每轮超时 900 秒，初次生成后至多三次自动修复。

单机单进程运行，文件在 ~/.openpytea/paper-projects 下，环境变量 OPENPYTEA_PAPER_JOBS 可覆盖。每个任务目录保存原件、task.json 和各版本的 project.json、provenance.json、report.md、validation.json。仅监听本机。项目管理及经济情景沿用已有 GUI 服务，新提取任务通过项目内容传递给这些页面。

新接口以 /api/paper-projects 为前缀。GET 读取历史，POST 用 multipart 上传 file、supplements、mode、instructions、method。GET /{id}/events 订阅状态，GET /{id}/project.json 下载文件。写请求携带 X-OpenPyTEA 头，值为 paper。

## 测试

离线测试使用模拟的 CLI 子进程和真实的 OpenPyTEA 计算。

```bash
PYTHONPATH=src:backend-paper python -m unittest discover -s backend-paper -v
(cd frontend-paper && npm run build)
(cd frontend-paper/tests/paper && npm install --no-package-lock)
(cd frontend-paper && node tests/paper/scenario.mjs)
```

下列可选实测会将示例论文文本发送至本机配置的模型服务，输出保存在 outputs/paper-analysis-任务ID。

```bash
PYTHONPATH=src python backend-paper/live_test.py
```

## 经济情景和 LCOP

在 Project → Import cases from a paper 中，首次提交可以同时选择正文和补充材料。草稿生成并确认后点击 Apply scenarios。已有基础项目时，在尚未选择论文的页面点 Economic scenarios，上传项目。要复现 D01，可直接载入 [base.json](../examples/paper_cases/d01_co_plasma_electrolysis/scenario_test/base.json) 和 [settings.json](../examples/paper_cases/d01_co_plasma_electrolysis/scenario_test/settings.json)，或从 Run history 打开已保存的批次。

1. 在 Technical routes 勾选工厂，逐项检查基础币种、主产品单位和各投入的物量单位。生产和消耗按运行日输入。首个产品为主产品。不同产品或单位的结果分别解读。
2. 在 Regional prices 选择地区年份或自定义情景。中国电价需选档，若换汇须填写每 CNY 对应的 USD。欧洲按各工厂全年购电量匹配档位。合同电价覆盖库价，输入 0 代表明确免费。勾选 Retain base prices 后允许未匹配项沿用原价。工资、土地和设备投资保留基础口径。缺价、缺单位或缺必要技术参数会阻止相应组合出数。
3. 高级设置 JSON 可按物料指定 overrides（value、unit、note）、quotes（工作表报价标识）和 proxies（规格替代依据）。示例见 D01 的 settings.json。修改后点击 Apply edited settings。Common finance 统一设置折现率、寿命或税率，利率用小数。留空则使用基础值。可选 route_details 下的 reference 提供原始投资、固定费用、产量和各投入年成本，按 absolute_tolerance 核对。请按论文精度选择容差。未配置时试算只验证可计算性。
4. Review inputs 检查匹配、缺项、单位和来源。可回到论文工作台补充数据，接受新版本后重新运行。切换情景、预检和普通重算均不调用模型。
5. Run LCOP 生成税前 LCOP 矩阵并保存批次。ZIP 内每情景仅包含成功工厂。resolution.json 保存组合、报价及换算、沿用项、代用假设和错误。重试使用原批次保存的输入，修改配置后需新建批次。删除论文不会清理独立批次中的输入和证据副本。

数据目录默认为仓库的 finacial_scenerio，环境变量 OPENPYTEA_SCENARIOS 可覆盖。仅支持当前中欧两份工作簿格式。物料别名有限，不能保证所有名称和规格自动匹配。当前结果为部分地区化，未对所有原价做通胀、指数或地区调整。单一整厂投资没有设备基础时仍需补充建模。

| 接口                           | 方法      | 用途                          |
| ------------------------------ | --------- | ----------------------------- |
| /api/scenarios                 | GET       | 地区年份、可用报价数、物料    |
| /api/scenarios/prices?id=…     | GET       | 报价与来源                    |
| /api/scenarios/resolve         | POST      | 预检路线与价格                |
| /api/scenarios/complete        | POST      | 在原论文会话补全和试算        |
| /api/scenario-runs             | GET、POST | 批次历史、发起计算            |
| /api/scenario-runs/{id}        | GET       | 进度和结果                    |
| /api/scenario-runs/{id}/export | GET       | 下载项目、CSV、SVG 和审查记录 |
| /api/scenario-runs/{id}/retry  | POST      | 以保存的输入重试未完成组合    |

运行 D01 的模型实测会将正文及附件文本交给本机配置的模型服务，使用校准后的 D01 专用指令，程序自动模拟协作确认。模型响应会变化，详见 [验收报告](../examples/paper_cases/d01_co_plasma_electrolysis/scenario_test/README.md)。

```bash
PYTHONPATH=.:src:backend python backend/tests/live_d01.py
```
