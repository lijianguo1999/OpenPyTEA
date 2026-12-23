# 论文完整路线提取器

该脚本从 MinerU 或兼容的 Markdown 论文中识别**完整流程路线**，将案例映射到 OpenPyTEA `project.json` 标准结构。JSON 中不添加 OpenPyTEA 不认识的字段。路线顺序、来源证据、技术经济提取内容和缺失字段保存在 `case_manifest.json` 和 `cases.md`。当前阶段不保证可计算，地区年份价格情景不展开。

## API 顺序

脚本本地先分段 Markdown、给正文段落和图片引用编号。之后依次调用：

1. `01_discover` 发送摘要、路线相关正文及方法段落，识别比较组、控制条件、完整路线族和配置数量。
2. `01b_figures_*` 仅在指定 `--include-images` 时运行。它只发送发现阶段指出的图像引用，图片可用 Markdown 本地路径，也可用远程 URL。当前 BREX 测试跳过图片。
3. `02_extract_routes_v2_*` 每个路线比较组一次，逐条提取完整路线顺序、进料/中间体/产品、论文参数和来源段落。文本只报告组合数量时，记录路线族级占位记录，不虚构每一个成员。
4. `03_audit` 将候选记录与来源段落再次核对。`--resume` 且此前审查调用被中断时，使用本地一致性检查并标记 `needs_review`，不伪称完成了模型复核。

每个请求及响应摘要写入 `api_calls.jsonl` 和 `api_responses/`。不记录或打印密钥。已完成调用可断点恢复。请求超时和重试次数可通过 `.env` 的 `AICODEMIRROR_TIMEOUT_SECONDS` 调整。脚本采用兼容 OpenAI Chat Completions 的 `/v1/chat/completions` 格式，模型、API 地址和 token 从 `AICODEMIRROR_MODEL`、`AICODEMIRROR_BASE_URL`、`AICODEMIRROR_API_KEY` 读取。

## 运行示例

在仓库根目录执行：

```bash
python examples/paper_Extract/openpytea_extract/paper_to_project.py \
  examples/paper_Extract/MinerU_markdown_ssrn-7757180_2132799560131891200.md \
  --output examples/paper_Extract/results/brex_text_only
```

继续已中断的任务：

```bash
python examples/paper_Extract/openpytea_extract/paper_to_project.py \
  examples/paper_Extract/MinerU_markdown_ssrn-7757180_2132799560131891200.md \
  --output examples/paper_Extract/results/brex_text_only --resume
```

启用路线图视觉识别时添加 `--include-images`。远程图像会作为 URL 传给兼容的多模态接口。本地图片以 base64 图像内容传入。API Key 只放本地 `.env` 或进程环境变量。

## BREX 文本测试范围

输入 Markdown 有 145 个正文段落和 37 个图片引用。此次路线识别执行了路线发现和一个路线族提取 API 调用，并复用了成功响应。发现请求约 62 秒，路线提取约 30 秒。最后的模型审查阶段被中断，因此恢复时由脚本执行快速本地一致性检查并标记 `needs_review`。

正文确认了三类完整路线族，预处理后湿法冶金 24 种组合、直接火法 8 种组合、预处理后火法 56 种组合。图像识别关闭，因此输出三个路线族占位 plant，**不是**88 个具体配置的完整枚举。需要理解图 2 流程和图 3–5 图例/配置后，才可确定具体组合成员。BREX 的 NMC811、参考容量、利率和项目寿命等提取内容及原文段落见测试目录。该测试没有应用中国或欧洲经济情景，也没有运行 OpenPyTEA。
