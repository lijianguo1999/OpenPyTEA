# 用 Codex CLI 测试论文提取

[上次 BREX 测试的英文提示词](brex_original.md)保留了当时脚本的指令，原 Python 插值改为三个占位符。[通用中文提示词](paper_to_project.md)是现在的默认版本。两者都使用一次 `codex exec` 调用。通用版中划分的步骤是同一轮任务的操作顺序。

## 用同一篇论文比较两版提示词

在仓库根目录运行。需要 Python、pypdf 和已配置的 Codex CLI。默认模板为 [case_study_1/project.json](../../examples/input_configs/case_study_1/project.json)。脚本会把带 PDF 页码的可选文本和模板发送给 Codex 配置的模型，默认中文提示词还提供原件路径、项目目录和 Python 解释器。Codex 继承本机权限和会话设置，可以读取原件、渲染页面、执行命令和联网，请仅使用可信输入。每次测试使用独立的输出目录，避免覆盖此前生成的同名文件。

```bash
python scripts/test_codex_python.py \
  --extract-paper examples/input_configs/case_brex/ssrn-7757180.pdf \
  --prompt-file scripts/prompts/brex_original.md \
  --output-dir examples/input_configs/case_brex/retest_original

python scripts/test_codex_python.py \
  --extract-paper examples/input_configs/case_brex/ssrn-7757180.pdf \
  --output-dir examples/input_configs/case_brex/retest_general
```

给任一命令追加 `--preview-prompt` 可离线查看完整输入，不启动 Codex。输出包含论文全文，请留意保存位置。自定义时复制通用提示词，再用 `--prompt-file` 指向副本。保留以下占位符各一次，JSON 里的普通大括号无需转义。

| 占位符 | 由脚本填入 |
| --- | --- |
| `{{pdf_name}}` | PDF 文件名 |
| `{{template_json}}` | `--template` 指定的多工厂 JSON |
| `{{paper_text}}` | 由 pypdf 提取的带页码文本 |

## BREX 专项复核提示词

如需专门复核这篇论文，可以把下面一段加到通用版副本的“以下为输入数据”之前。跨论文测试请使用默认版，避免向模型提示预期答案。

> 重点核对第 14 页 TEA of recycling routes、第 19 页系统边界与第 20 页组合分析。以完整退役电池包开始的回收路线作为收录范围。解释独立预处理、外购黑粉的独立湿法、EverBatt 对照、单步技术替换和完整路线各自的用途。核对黑粉在当前边界内是否跨厂买卖。分别列出各类路线的报告组合数、可逐条还原的配置数和经济或技术情景数。只对能明确对应到同一参考规模的运行小时、进料和财务参数进行换算。保留每吨进料的成本口径并核对是否存在明确的主产品。说明还需哪些数据才能做地区情景下的 LCOP 计算。

## 人工验收要点

- 第 14、20 页列出预处理接湿法 24 种、直接火法 8 种、预处理接火法 56 种。正文未逐一列出全部组合。只有族级证据时，预期为三条族占位。420 指地区、化学体系与规模组合成的情景数。
- 第 19 页给出 10 kt/年、7,200 小时/年、10% 利率及 10 年寿命。按参考年进料等于年处理量、运行时满负荷换算，利用率为 7,200 / 8,760，进料为 10,000 / 300 吨/运行日。核对回算的年量，保留换算条件。回收产品数量仍需单独证据。
- 核对 `project.json` 和 `missing_inputs.md` 是否逐条对应。确认无示例制氢数据、无重复的中间物流、无用整厂总投资填充设备购置费的情况。脚本校验结构，路线判断和证据仍需人工复核。成功生成草稿不保证可以运行 TEA。
- 如果模型只交付缺失说明，脚本保存为 `no_project.md` 并返回非零状态。不要将同一目录的旧项目当作本次结果。
