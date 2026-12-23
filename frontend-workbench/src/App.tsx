import { useMemo, useRef, useState } from "react";

type Mode = "paper" | "manual";
type Page = "overview" | "model" | "scenarios" | "runs" | "analysis";
type Scenario = { id: number; name: string; electricity: number; feedstock: number; discount: number; utilization: number; lcop: number; delta: string };

const initialScenarios: Scenario[] = [
  { id: 1, name: "基准情景", electricity: 0.62, feedstock: 3280, discount: 0.08, utilization: 0.82, lcop: 4126, delta: "基准" },
  { id: 2, name: "低电价情景", electricity: 0.38, feedstock: 3280, discount: 0.08, utilization: 0.82, lcop: 3658, delta: "−11.3%" },
  { id: 3, name: "高原料价情景", electricity: 0.62, feedstock: 4100, discount: 0.08, utilization: 0.82, lcop: 4382, delta: "+6.2%" },
];

const navItems: { id: Page; label: string; icon: string }[] = [
  { id: "overview", label: "研究概览", icon: "◫" },
  { id: "model", label: "模型与证据", icon: "⌘" },
  { id: "scenarios", label: "经济情景", icon: "◷" },
  { id: "runs", label: "运行与比较", icon: "▥" },
  { id: "analysis", label: "深入分析", icon: "⌁" },
];

function App() {
  const [mode, setMode] = useState<Mode>("paper");
  const [page, setPage] = useState<Page>("overview");
  const [showNewStudy, setShowNewStudy] = useState(false);
  const [showAgent, setShowAgent] = useState(true);
  const [running, setRunning] = useState(false);
  const [scenarios, setScenarios] = useState(initialScenarios);
  const [fileName, setFileName] = useState("jouny_2018_green_methanol.md");
  const [notice, setNotice] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const activeTitle = mode === "paper" ? "绿色甲醇合成路线" : "绿氢制氨工艺模型";
  const avgLcop = useMemo(() => Math.round(scenarios.reduce((s, row) => s + row.lcop, 0) / Math.max(scenarios.length, 1)), [scenarios]);

  const createStudy = (nextMode: Mode) => {
    setMode(nextMode);
    setPage(nextMode === "paper" ? "model" : "model");
    setShowNewStudy(false);
    setNotice(nextMode === "paper" ? "已创建论文案例重算研究。请导入 Markdown 论文。" : "已创建手动建模研究。请完善工艺模型参数。");
    if (nextMode === "paper") setFileName("");
  };

  const addScenario = () => {
    const id = Date.now();
    setScenarios((items) => [...items, { id, name: `新情景 ${items.length}`, electricity: 0.55, feedstock: 3500, discount: 0.08, utilization: 0.8, lcop: 3980, delta: "待运行" }]);
    setNotice("已添加经济情景。修改参数后运行模型以更新结果。");
  };

  const runModel = () => {
    setRunning(true);
    setNotice("正在为所选情景调用 OpenPyTEA 计算模型…");
    window.setTimeout(() => {
      setRunning(false);
      setPage("runs");
      setNotice("演示运行完成。当前结果为界面原型中的示例数据。");
    }, 1100);
  };

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand"><div className="brand-mark">T<span>·</span></div><div><b>TEA Studio</b><small>研究工作台</small></div></div>
        <button className="workspace-select"><span className="workspace-dot">L</span><span><b>实验室工作区</b><small>个人空间</small></span><span className="chevron">⌄</span></button>
        <div className="side-label">工作台</div>
        <button className="side-link selected"><span>▦</span>当前研究</button>
        <button className="side-link" onClick={() => setShowNewStudy(true)}><span>＋</span>新建研究</button>
        <div className="side-label side-label-spaced">研究项目 <button aria-label="新建项目" onClick={() => setShowNewStudy(true)}>＋</button></div>
        <button className="project-link active-project"><span className="project-file">◈</span><span><b>{activeTitle}</b><small>{mode === "paper" ? "论文案例重算" : "手动 TEA 模型"}</small></span></button>
        <button className="project-link"><span className="project-file muted">◈</span><span><b>生物质制航煤评估</b><small>手动 TEA 模型</small></span></button>
        <div className="sidebar-bottom">
          <div className="storage-card"><span className="storage-icon">↗</span><div><b>本地研究空间</b><small>项目数据保存在本机</small></div><span className="green-dot" /></div>
          <button className="profile"><span className="avatar">J</span><span><b>研究人员</b><small>本地账户</small></span><span className="dots">···</span></button>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar"><div className="breadcrumbs"><span>研究项目</span><i>/</i><strong>{activeTitle}</strong><span className="saved"><span className="green-dot" />已保存</span></div></header>

        <section className="study-head">
          <div className="study-title-wrap">
            <div className={`mode-icon ${mode}`}><span>{mode === "paper" ? "▤" : "⌘"}</span></div>
            <div><div className="eyebrow">{mode === "paper" ? "论文案例重算" : "手动建立模型"}<span className="badge-draft">进行中</span></div><h1>{activeTitle}</h1><p>{mode === "paper" ? "基于论文工艺参数，评估不同经济条件下的平准化成本。" : "通过工艺与设备输入构建模型，并评估自定义经济情景。"}</p></div>
          </div>
          {page !== "runs" && <div className="study-controls"><button className="primary-button" onClick={runModel} disabled={running}><span>{running ? "◌" : "▶"}</span>{running ? "计算中…" : "运行模型"}</button></div>}
        </section>

        <div className="workspace-grid">
          <div className="content-column">
            <nav className="page-tabs">{navItems.map((item) => <button key={item.id} className={page === item.id ? "page-tab active" : "page-tab"} onClick={() => setPage(item.id)}><span>{item.icon}</span>{item.label}{item.id === "scenarios" && <i className="tab-count">{scenarios.length}</i>}</button>)}</nav>
            {notice && <div className="notice"><span>✓</span>{notice}<button onClick={() => setNotice("")}>×</button></div>}
            {page === "overview" && <Overview mode={mode} fileName={fileName} scenarios={scenarios} avgLcop={avgLcop} setPage={setPage} />}
            {page === "model" && <ModelPage mode={mode} fileName={fileName} setFileName={setFileName} fileRef={fileRef} setNotice={setNotice} />}
            {page === "scenarios" && <ScenarioPage scenarios={scenarios} setScenarios={setScenarios} addScenario={addScenario} />}
            {page === "runs" && <RunsPage scenarios={scenarios} running={running} runModel={runModel} mode={mode} />}
            {page === "analysis" && <AnalysisPage setNotice={setNotice} />}
          </div>
          {showAgent && <AgentPanel mode={mode} setPage={setPage} onClose={() => setShowAgent(false)} />}
          {!showAgent && <button className="show-agent" onClick={() => setShowAgent(true)}>✧ 显示 Agent</button>}
        </div>
      </main>
      {showNewStudy && <div className="modal-backdrop" onClick={() => setShowNewStudy(false)}><div className="new-study-modal" onClick={(e) => e.stopPropagation()}><button className="modal-close" onClick={() => setShowNewStudy(false)}>×</button><span className="modal-kicker">新建工作流</span><h2>你想从哪里开始？</h2><p>选择任务类型，工作台会为你准备合适的建模与运行步骤。</p><div className="mode-cards"><button className="mode-card" onClick={() => createStudy("paper")}><span className="mode-card-icon paper-icon">▤</span><b>重算论文案例</b><small>导入 Markdown，提取有来源的模型输入，并在自定义经济情景下重新计算。</small><span className="mode-card-cta">创建论文研究 <i>→</i></span></button><button className="mode-card" onClick={() => createStudy("manual")}><span className="mode-card-icon manual-icon">⌘</span><b>手动建立模型</b><small>录入工艺和设备参数，创建经济情景并比较 LCOP。</small><span className="mode-card-cta">创建手动模型 <i>→</i></span></button></div><div className="modal-foot"><span>◈</span> 两种工作流共用同一计算引擎和情景管理</div></div></div>}
      <input ref={fileRef} type="file" accept=".md,.markdown,text/markdown" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) { setFileName(f.name); setNotice(`已选择 ${f.name}。演示模式不会上传文件。`); } }} />
    </div>
  );
}

function Overview({ mode, fileName, scenarios, avgLcop, setPage }: { mode: Mode; fileName: string; scenarios: Scenario[]; avgLcop: number; setPage: (p: Page) => void }) {
  return <>
    <div className="overview-intro"><div><span className="section-kicker">研究概览</span><h2>研究状态</h2></div><button className="text-button" onClick={() => setPage("runs")}>运行记录 <span>→</span></button></div>
    <div className="metric-row"><Metric label="经济情景" value={`${scenarios.length} 个`} detail="共用同一工艺模型" icon="◷" tone="mint" /><Metric label="模型状态" value={mode === "paper" && !fileName ? "待导入论文" : "待确认输入"} detail="确认后即可运行" icon="⌘" tone="sand" /><Metric label="最近 LCOP" value={fileName ? `${avgLcop.toLocaleString()} 元/t` : "—"} detail="演示数据" icon="↗" tone="blue" /></div>
    <div className="section-heading"><div><h3>建议下一步</h3></div></div>
    <div className="next-step-card"><div className="next-icon">{mode === "paper" && !fileName ? "▤" : "!"}</div><div className="next-copy"><b>{mode === "paper" && !fileName ? "导入论文 Markdown" : "核对模型输入与来源"}</b><p>{mode === "paper" && !fileName ? "抽取案例参数，并为每项参数保留论文来源。" : "缺失参数和边界假设需要确认后才能计算。"}</p></div><button className="primary-button compact" onClick={() => setPage("model")}>继续 <span>→</span></button></div>
    <div className="section-heading scenarios-heading"><div><h3>经济情景</h3><p>同一模型下切换假设，无需复制设备配置</p></div><button className="text-button" onClick={() => setPage("scenarios")}>管理情景 <span>→</span></button></div>
    <div className="scenario-preview">{scenarios.slice(0, 3).map((s, i) => <div className="scenario-preview-row" key={s.id}><span className={`scenario-color color-${i}`} /><b>{s.name}</b><span className="scenario-assumption">电价 {s.electricity.toFixed(2)} 元/kWh</span><span className="scenario-value">{s.lcop.toLocaleString()} <small>元/t</small></span><span className={`delta ${i === 1 ? "positive" : i === 2 ? "negative" : "neutral"}`}>{s.delta}</span></div>)}</div>
    <div className="bottom-actions"><span><i className="green-dot" /> 计算由 OpenPyTEA 执行</span></div>
  </>;
}

function Metric({ label, value, detail, icon, tone }: { label: string; value: string; detail: string; icon: string; tone: string }) {
  return <div className="metric-card"><div className={`metric-icon ${tone}`}>{icon}</div><div className="metric-label">{label}</div><b className="metric-value">{value}</b><small>{detail}</small></div>;
}

function ModelPage({ mode, fileName, setFileName, fileRef, setNotice }: { mode: Mode; fileName: string; setFileName: (s: string) => void; fileRef: React.RefObject<HTMLInputElement | null>; setNotice: (s: string) => void }) {
  return <>
    <div className="page-title-row"><div><span className="section-kicker">{mode === "paper" ? "模型输入" : "手动建模"}</span><h2>{mode === "paper" ? "论文案例与模型输入" : "工艺模型"}</h2><p>{mode === "paper" ? "核对提取参数、单位与来源，再确认模型用于计算。" : "录入工艺、产能和设备数据。"}</p></div></div>
    {mode === "paper" && <div className="upload-card"><div className="upload-icon">↥</div><div className="upload-info"><b>{fileName || "导入论文 Markdown"}</b><p>{fileName ? "Markdown 文件 · 演示文件，未上传至后端" : "选择 .md 文件，Agent 将提取案例参数并保留原文证据。"}</p></div><button className="outline-button" onClick={() => fileRef.current?.click()}>{fileName ? "更换文件" : "选择文件"}</button><button className="quiet-button" title="移除文件" onClick={() => { setFileName(""); setNotice("已移除论文文件。"); }}>×</button></div>}
    <div className="model-section-head"><div><h3>工艺与产能</h3><p>模型版本 v1 · 参数需经用户确认后才进入计算</p></div><span className="status-pill warning">● 2 项待确认</span></div>
    <div className="input-table"><div className="input-row header-row"><span>参数</span><span>当前值</span><span>来源 / 状态</span><span /></div><InputRow name="工艺路线" value="CO₂ 加氢制甲醇" source={mode === "paper" ? "论文 · 第 3 节" : "用户输入"} state="已确认" /><InputRow name="年产能" value="100,000 t/y" source={mode === "paper" ? "表 2 · 设计产能" : "用户输入"} state="已确认" /><InputRow name="CO₂ 转化率" value="92 %" source={mode === "paper" ? "论文 · 第 4.1 节" : "用户输入"} state="需确认" /><InputRow name="电解槽效率" value="待补充" source={mode === "paper" ? "未在文中找到" : "必填参数"} state="缺失" /><InputRow name="系统边界" value="工厂门口（Gate-to-gate）" source={mode === "paper" ? "Agent 建议 · 请核对" : "用户输入"} state="需确认" /></div>
    <div className="evidence-strip"><span className="evidence-mark">“</span><div><small>来源证据 · 论文第 4.1 节</small><p>“The overall CO₂ conversion reached 92% under the optimized operating conditions...”</p></div><button className="text-button">查看原文 <span>↗</span></button></div>
    <div className="model-footer"><span>✧ 缺失参数需补充，建议值需确认。</span><button className="text-button" onClick={() => setNotice("模型输入已标记为待确认。")}>标记已核对 <span>→</span></button></div>
  </>;
}

function InputRow({ name, value, source, state }: { name: string; value: string; source: string; state: string }) {
  const warning = state !== "已确认";
  return <div className="input-row"><span className="input-name">{name}</span><input aria-label={name} defaultValue={value} className={state === "缺失" ? "missing-input" : ""} /><span className="input-source"><small>{source}</small><span className={`status-pill ${warning ? "warning" : "ok"}`}>{state}</span></span><button className="row-more" title="更多">···</button></div>;
}

function ScenarioPage({ scenarios, setScenarios, addScenario }: { scenarios: Scenario[]; setScenarios: (fn: (old: Scenario[]) => Scenario[]) => void; addScenario: () => void }) {
  const update = (id: number, key: keyof Scenario, value: string) => setScenarios((old) => old.map((s) => s.id === id ? { ...s, [key]: key === "name" ? value : Number(value) } : s));
  return <>
    <div className="page-title-row"><div><span className="section-kicker">共享输入集</span><h2>经济情景</h2><p>情景仅覆盖经济假设。工艺与设备模型在所有情景中保持一致。</p></div><button className="primary-button" onClick={addScenario}>＋ 新建情景</button></div>
    <div className="scenario-table-wrap"><table className="scenario-table"><thead><tr><th>情景名称</th><th>电价 <small>元/kWh</small></th><th>原料价格 <small>元/t</small></th><th>折现率 <small>%</small></th><th>利用率 <small>%</small></th><th>LCOP <small>元/t</small></th><th>变化</th></tr></thead><tbody>{scenarios.map((s, i) => <tr key={s.id}><td><span className={`scenario-color color-${i % 3}`} /><input aria-label="情景名称" value={s.name} onChange={(e) => update(s.id, "name", e.target.value)} /></td><td><input value={s.electricity} type="number" step="0.01" onChange={(e) => update(s.id, "electricity", e.target.value)} /></td><td><input value={s.feedstock} type="number" onChange={(e) => update(s.id, "feedstock", e.target.value)} /></td><td><input value={s.discount * 100} type="number" onChange={(e) => update(s.id, "discount", String(Number(e.target.value) / 100))} /></td><td><input value={s.utilization * 100} type="number" onChange={(e) => update(s.id, "utilization", String(Number(e.target.value) / 100))} /></td><td className="table-lcop">{s.lcop.toLocaleString()}</td><td><span className={`delta ${i === 1 ? "positive" : i === 2 ? "negative" : "neutral"}`}>{s.delta}</span></td></tr>)}</tbody></table></div>
    <div className="scenario-actions"><span className="muted-text">情景只保存经济假设，模型输入保持不变。</span></div>
  </>;
}

function RunsPage({ scenarios, running, runModel, mode }: { scenarios: Scenario[]; running: boolean; runModel: () => void; mode: Mode }) {
  const chartValues = scenarios.map((s) => Math.max(16, Math.min(150, s.lcop / 31)));
  return <>
    <div className="page-title-row"><div><span className="section-kicker">运行记录 · 最近一次</span><h2>情景结果比较</h2><p>{mode === "paper" ? "论文报告值、复现基准和用户情景并列呈现。" : "同一工艺模型在不同经济假设下的计算结果。"}</p></div><button className="primary-button" onClick={runModel} disabled={running}>{running ? "计算中…" : "↻ 重新运行"}</button></div>
    <div className="run-summary"><div><small>运行状态</small><b><i className="green-dot" />{running ? "正在计算" : "已完成"}</b></div><div><small>模型版本</small><b>v1 · 绿色甲醇基准模型</b></div><div><small>计算引擎</small><b>OpenPyTEA</b></div><div><small>运行时间</small><b>刚刚 · 示例</b></div></div>
    {mode === "paper" && <div className="paper-benchmark"><span className="benchmark-icon">⌖</span><div><b>论文对照基准</b><p>原文报告 LCOP <strong>3,980 元/t</strong> · 模型复现 <strong>4,012 元/t</strong></p></div><span className="benchmark-diff">+0.8%</span><button className="text-button">查看对照口径 →</button></div>}
    <div className="results-chart-card"><div className="chart-title"><div><h3>不同情景下的 LCOP</h3><p>单位 · 元/t</p></div></div><div className="bar-chart">{scenarios.map((s, i) => <div className="bar-column" key={s.id}><span className="bar-value">{s.lcop.toLocaleString()}</span><div className={`bar bar-${i % 3}`} style={{ height: `${chartValues[i]}%` }} /><small>{s.name}</small></div>)}</div><div className="chart-axis"><span>0</span><span>2,000</span><span>4,000</span><span>6,000</span></div></div>
    <div className="section-heading result-table-heading"><div><h3>运行结果明细</h3><p>每行对应固定的模型版本与经济情景版本</p></div><button className="text-button">导出结果 <span>↗</span></button></div>
    <div className="result-table-wrap"><table className="result-table"><thead><tr><th>经济情景</th><th>LCOP <small>元/t</small></th><th>相对基准</th><th>模型</th><th>状态</th><th /></tr></thead><tbody>{scenarios.map((s, i) => <tr key={s.id}><td><span className={`scenario-color color-${i % 3}`} /><b>{s.name}</b></td><td className="table-lcop">{s.lcop.toLocaleString()}</td><td className={`delta ${i === 1 ? "positive" : i === 2 ? "negative" : "neutral"}`}>{s.delta}</td><td>模型 v1</td><td><span className="status-pill ok">已完成</span></td><td><button className="row-more">···</button></td></tr>)}</tbody></table></div>
  </>;
}

function AnalysisPage({ setNotice }: { setNotice: (s: string) => void }) {
  return <><div className="page-title-row"><div><span className="section-kicker">模型诊断</span><h2>深入分析</h2><p>基于已保存的运行结果执行敏感性、Tornado 与 Monte Carlo 分析。</p></div><button className="primary-button" onClick={() => setNotice("分析任务已加入队列。")}>＋ 新建分析</button></div><div className="analysis-cards"><button className="analysis-card" onClick={() => setNotice("已打开敏感性分析配置。")}>◈<b>敏感性分析</b><small>逐项改变参数，评估 LCOP 响应。</small><span>配置分析 →</span></button><button className="analysis-card" onClick={() => setNotice("已打开 Monte Carlo 配置。")}>▥<b>Monte Carlo</b><small>对关键变量分布抽样，量化结果不确定性。</small><span>配置分析 →</span></button><button className="analysis-card" onClick={() => setNotice("已打开结果归档。")}>⌁<b>结果与导出</b><small>查看历史运行与分析任务，导出可复现数据。</small><span>查看归档 →</span></button></div></>;
}

function AgentPanel({ mode, setPage, onClose }: { mode: Mode; setPage: (p: Page) => void; onClose: () => void }) {
  return <aside className="agent-panel"><div className="agent-panel-head"><div className="agent-avatar">✧</div><div><b>研究 Agent</b><small><i className="green-dot" />待审阅</small></div><button className="panel-close" onClick={onClose}>×</button></div><div className="agent-scroll"><p className="agent-summary">{mode === "paper" ? "我已整理论文案例输入。确认缺失参数和计算边界后，可以运行经济情景。" : "我会检查模型输入，并在确认后运行所选经济情景。"}</p><div className="task-plan"><b>任务进度</b><div className="plan-row complete"><span>✓</span>{mode === "paper" ? "论文案例已识别" : "模型输入已读取"}</div><div className="plan-row attention"><span>!</span>有 2 项输入待确认</div><div className="plan-row"><span>3</span>运行并比较情景结果</div></div><div className="agent-question"><div className="question-top"><span>待确认</span><span className="question-count">2</span></div><p>电解槽效率缺失，系统边界需要核对。</p><button className="question-link" onClick={() => setPage("model")}>检查模型输入 <span>→</span></button></div><div className="agent-disclosure">建议由 Agent 提出，模型计算由 OpenPyTEA 执行。</div></div></aside>;
}

export default App;
