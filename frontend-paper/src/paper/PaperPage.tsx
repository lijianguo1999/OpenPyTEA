import { useState, useEffect, useRef, useCallback } from "react";
import type { ReactNode } from "react";
import { request, action, watch, askAssistant, getAssistantMessages, type AssistantMessage, type History } from "./api";
import { confirmPaperDraft, getBase } from "../api/client";
import type { ProjectOverview } from "../types";
import {
  platform,
  sampleUrl,
  sampleFile,
  schema,
  storageKey,
  readLibrary,
  newTask,
  latest,
  missing,
  rules,
  download,
  reply,
} from "./model";
import type { Message, Method, Task, Version } from "./model";
import Results from "./Results";
import ScenarioEditor from "./ScenarioEditor";
import type { ScenarioChange } from "./scenario";
import BatchSetup from "../batch/BatchSetup";
import { setupUrl } from "../batch/workflow";
import Scenarios from "../scenarios/Scenarios";
import { tr, useLocale } from "../i18n";
import "./paper.css";

function Dialog({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const { locale } = useLocale();
  const l = (zh: string, en: string) => tr(locale, zh, en);
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current!;
    el.showModal();
    return () => el.close();
  }, []);
  return (
    <dialog className="paper-dialog" ref={ref} aria-label={title} onCancel={close}>
      <div className="paper-row">
        <h2>{title}</h2>
        <button className="paper-link" aria-label={l("关闭", "Close")} onClick={close}>
          ✕
        </button>
      </div>
      {children}
    </dialog>
  );
}


function paperProgressText(text: string | undefined, locale: "zh-CN" | "en") {
  if (!text) return "";
  if (locale === "en") return text.replace(/Codex/gi, "Tea Audit Agent").replace(/OpenPyTEA/gi, "Tea Audit Agent");
  const exact: Record<string, string> = {
    "Codex is building the project from paper evidence…": "正在根据论文证据构建项目…",
    "Codex is building the project from paper evidence...": "正在根据论文证据构建项目…",
    "Reading uploaded documents…": "正在读取上传的文档…",
    "More information needed": "需要补充更多信息",
    "Analysis cancelled": "分析已取消",
    "Running OpenPyTEA for all routes…": "正在校验所有技术路线…",
    "Running OpenPyTEA for all routes...": "正在校验所有技术路线…",
    "Waiting for your answer": "等待您回答问题",
  };
  if (exact[text]) return exact[text];
  return text
    .replace(/Codex is building the project from paper evidence…?/gi, "正在根据论文证据构建项目…")
    .replace(/Codex is repairing the project\s*·\s*(\d+\/\d+)/gi, "正在修复项目（第 $1 次）")
    .replace(/Extracting paper evidence with Responses API\s*·\s*(\d+\/\d+)/gi, "正在提取论文证据（第 $1 次）")
    .replace(/Running OpenPyTEA for all routes…?/gi, "正在校验所有技术路线…")
    .replace(/Reading uploaded documents…?/gi, "正在读取上传的文档…")
    .replace(/Converting inputs locally with Pint and verifying OpenPyTEA…?/gi, "正在本地换算输入并校验计算结果…")
    .replace(/Detected (\d+) economic discrepancies/gi, "发现 $1 项经济参数差异")
    .replace(/Service restarted\. Retry the analysis\./gi, "服务已重启，请重新尝试分析。")
    .replace(/Analysis cancelled/gi, "分析已取消")
    .replace(/More information needed/gi, "需要补充更多信息")
    .replace(/Verified · Review changes/gi, "校验完成 · 请查看变更")
    .replace(/Review changes/gi, "查看变更")
    .replace(/Codex/gi, "Tea Audit Agent")
    .replace(/OpenPyTEA/gi, "Tea Audit Agent");
}

function isAssistantMessage(message: Message | AssistantMessage): message is AssistantMessage {
  return "role" in message && typeof message.role === "string";
}

function SaveMethod({ task, save }: { task: Task; save: (method: Method) => void }) {
  const { locale } = useLocale();
  const l = (zh: string, en: string) => tr(locale, zh, en);
  const [kind, setKind] = useState("Prompt");
  const [name, setName] = useState("");
  const reusable = [...new Set([...rules, ...task.versions.flatMap((v) => (v.rule ? [v.rule] : []))])];
  const options = [...new Set([...reusable, ...task.messages.filter((m) => m.user).map((m) => m.text)])];
  const [selected, select] = useState(reusable);
  const [base, edit] = useState(task.method.text);
  const [notes, setNotes] = useState("");
  const [generating, generate] = useState(false);
  const [error, setError] = useState("");
  async function distill() {
    generate(true);
    setError("");
    try {
      const result = await action<{ text: string }>(task, "generate", { text: kind });
      setNotes((current) => [current, result.text].filter(Boolean).join("\n"));
      select([]);
    } catch (e) {
      setError(String(e));
    } finally {
      generate(false);
    }
  }
  const text = [base, ...selected.map((item) => "- " + item), notes].join("\n").trim();
  return (
    <div className="paper-stack">
      <div className="paper-row">
        <input
          aria-label={l("方法名称", "Method name")}
          placeholder={l("方法名称", "Method name")}
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <select aria-label={l("方法类型", "Method type")} value={kind} onChange={(e) => setKind(e.target.value)}>
          <option>{l("提示词", "Prompt")}</option>
          <option>{l("技能", "Skill")}</option>
        </select>
      </div>
      <p>{l("选择可复用的规则和要求。保存前请移除仅适用于当前论文的假设。", "Select reusable rules and requests. Remove paper-specific assumptions before saving.")}</p>
      {task.remote && (
        <button
          className="btn-secondary"
          disabled={generating || !!task.proposal || task.status === "running"}
          onClick={distill}
        >
          {generating ? l("正在整理…", "Drafting…") : l("从对话中整理要求", "Copy requests from conversation")}
        </button>
      )}
      {error && <p role="alert">{error}</p>}
      <div className="paper-list">
        {options.map((item) => (
          <label key={item}>
            <input
              type="checkbox"
              checked={selected.includes(item)}
              onChange={(e) =>
                select(e.target.checked ? [...selected, item] : selected.filter((s) => s !== item))
              }
            />
            {item}
          </label>
        ))}
      </div>
      <details>
        <summary>{l("编辑基础指令", "Edit base instructions")}</summary>
        <textarea rows={7} value={base} onChange={(e) => edit(e.target.value)} />
      </details>
      <textarea
        rows={generating || notes ? 7 : 2}
        placeholder={l("补充规则或工作步骤", "Additional rules or workflow steps")}
        value={notes}
        onChange={(e) => setNotes(e.target.value)}
      />
      <details>
        <summary>{l("预览", "Preview")} {kind}</summary>
        <pre>{text}</pre>
      </details>
      {kind === "Skill" && <p>{l("技能会保存为指令草稿，不会执行其中的脚本。", "Skills are stored as instruction drafts. Scripts are not executed.")}</p>}
      <button
        className="btn-primary"
        disabled={generating || !name.trim() || !text}
        onClick={() => save({ name: name.trim(), kind, text, id: crypto.randomUUID() })}
      >{l("保存方法", "Save method")}
      </button>
    </div>
  );
}

function AddCases({ task, onImported }: { task: Task; onImported: (o: ProjectOverview) => void }) {
  const { locale } = useLocale();
  const l = (zh: string, en: string) => tr(locale, zh, en);
  const [selected, set] = useState<number[]>([]);
  const [busy, wait] = useState(false);
  const [error, warn] = useState("");
  const [checked, verified] = useState("");
  async function validate() {
    wait(true);
    warn("");
    verified("");
    try {
      await action(task, "validate", { selected });
      verified("Selected cases passed the Tea Audit Agent calculation check.");
    } catch (e) {
      warn(String(e));
    } finally {
      wait(false);
    }
  }
  const { plants, project } = latest(task).project;
  async function confirm() {
    wait(true);
    try {
      const result = await confirmPaperDraft({
            source_document: task.file,
            summary: project.description,
            plants: plants.filter((_, i) => selected.includes(i)),
          });
      onImported(result);
    } catch (e) {
      warn(String(e));
      wait(false);
    }
  }
  return (
    <div className="paper-stack">
      <p>
        {l("将完整案例作为工厂添加到当前项目。比较区域 LCOP 时，请关闭此对话框并选择“应用情景”。草稿也可以先使用，再导入项目。", "Add complete cases as plants in the current project. To compare regional LCOP, close this dialog and choose Apply scenarios. You can use a draft before importing it.")}
      </p>
      {plants.map((p, i) => {
        const gaps = missing(p);
        return (
          <label key={p.name} className="paper-case">
            <input
              type="checkbox"
              disabled={!!gaps.length || busy}
              checked={selected.includes(i)}
              onChange={(e) => (
                verified(""),
                warn(""),
                set(e.target.checked ? [...selected, i] : selected.filter((n) => n !== i))
              )}
            />
            {p.name}
            <small>{gaps.length ? l("信息不完整 · ", "Incomplete · ") + gaps.join(", ") : l("可进行校验", "Ready for validation")}</small>
          </label>
        );
      })}
      {error && <p role="alert">{error}</p>}
      {task.remote && (
        <button className="btn-secondary" disabled={!selected.length || busy} onClick={validate}>{l("仅校验，不导入", "Validate without importing")}
        </button>
      )}
      {checked && <p role="status">{checked}</p>}
      <button className="btn-primary" disabled={!selected.length || busy} onClick={confirm}>
        {busy ? l("正在校验…", "Validating…") : l("添加所选案例（", "Add selected cases (") + selected.length + ")"}
      </button>
    </div>
  );
}

function Assistant({
  task,
  editScenario,
  change,
  review,
  execute,
  upload,
}: {
  task: Task;
  editScenario?: (text: string) => Promise<void>;
  change: (t: Task) => void;
  review: () => void;
  execute: (op: string, data?: object) => Promise<boolean>;
  upload: () => void;
}) {
  const { locale } = useLocale();
  const l = (zh: string, en: string) => tr(locale, zh, en);
  const [question, write] = useState("");
  const [assistantMessages, setAssistantMessages] = useState<AssistantMessage[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState("");
  const [productionReply, setProductionReply] = useState(false);
  const list = useRef<HTMLDivElement>(null);
  const hasProductionQuestion = !!task.question;
  useEffect(() => {
    setProductionReply(hasProductionQuestion);
  }, [task.id, hasProductionQuestion]);
  useEffect(() => {
    let active = true;
    if (task.remote) {
      setLoadingHistory(true);
      getAssistantMessages(task.id)
        .then(({ messages }) => {
          if (active) setAssistantMessages(messages);
        })
        .catch((e) => active && setSendError(String(e)))
        .finally(() => active && setLoadingHistory(false));
    } else {
      setAssistantMessages([]);
      setLoadingHistory(false);
    }
    return () => { active = false; };
  }, [task.id, task.remote]);
  useEffect(() => {
    list.current!.scrollTop = list.current!.scrollHeight;
  }, [task.messages, assistantMessages]);
  const running = task.status === "running";
  const currentRun = task.runs?.find((run) => run.id === task.run_id);
  const inputsChanged = !!currentRun && (currentRun.input_files ?? []).join("|") !== (task.files ?? []).map((f) => f.id).join("|");
  async function send(input: string, draft = false) {
    const q = input.trim();
    if (!q || sending || loadingHistory || (productionReply && (task.proposal || running))) return;
    setSendError("");
    if (task.remote && productionReply && task.question) {
      if (await execute("answer_question", { text: q, ref: task.question.id })) {
        write("");
        setProductionReply(false);
      }
      return;
    }
    if (task.remote) {
      setSending(true);
      try {
        const instruction = /^(?:请)?(?:将|把|新增|删除|移除|修改|调整|设置|set |change |add |remove |delete )/i.test(q)
          && /(?:改为|设为|调整为|单价|用量|折现率|税率|投入|采购|寿命|利用率|删除|移除|price|rate|remove|delete|[0-9] *%)/i.test(q)
          && !/[?？]|如何|怎么|为何|是否|为什么/.test(q);
        if (editScenario && (draft || instruction)) {
          await editScenario(q);
          write("");
          return;
        }
        const result = await askAssistant(task.id, q, locale === "en" ? "en" : "zh-CN");
        setAssistantMessages((prev) => [...prev, ...result.messages]);
        write("");
      } catch (e) {
        setSendError(String(e));
      } finally {
        setSending(false);
      }
      return;
    }
    const { text, version } = reply(task, q);
    change({
      ...task,
      messages: [...task.messages, { user: true, text: q }, { text }],
      proposal: version,
    });
    write("");
    if (version) review();
  }
  return (
    <section className="card paper-chat">
      <div className="paper-row paper-head">
        <h2>{l("论文提取助手", "Extraction assistant")}</h2>
        <span className="paper-tag">{task.remote ? l("论文助手", "Paper Assistant") : l("模拟模式", "Simulated")}</span>
      </div>
      <div className="paper-messages" ref={list} aria-live="polite">
        <div className="paper-file">
          {task.file}
          <small>
            {task.remote
              ? l("论文助手根据论文和已保存的运行记录作答。正式工作流由 Tea Audit Agent 执行。", "Paper Assistant answers from the paper and saved run records. Tea Audit Agent CLI is used by the production workflow.")
              : task.demo
                ? l("BREX · 已保存的提取", "BREX · Saved extraction")
                : l("本地文件 · 手动草稿", "Local file · Manual draft")}
          </small>
        </div>
        {(task.remote ? assistantMessages : task.messages).map((m, i) => (
          <div key={isAssistantMessage(m) ? m.id : i} className={(isAssistantMessage(m) ? m.role === "user" : m.user) ? "paper-user" : "paper-answer"}>
            <strong>{(isAssistantMessage(m) ? m.role === "user" : m.user) ? l("你", "You") : l("助手", "Assistant")}</strong>
            <div>{m.text}</div>
            {isAssistantMessage(m) && !!m.citations?.length && (
              <small className="paper-citations">{l("来源", "Sources")} · {m.citations.map((source) =>
                [source.path || source.file || source.id, source.page ? "p. " + source.page : ""].filter(Boolean).join(" · ")
              ).join("; ")}</small>
            )}
          </div>
        ))}
        {task.remote && loadingHistory && <p role="status">{l("正在加载对话…", "Loading conversation…")}</p>}
        {task.remote && (
          <div className="paper-evidence" role="status">
            <strong>{paperProgressText(task.progress, locale)}</strong>
            {task.question && (
              <>
                <p>{task.question.text}</p>
                <div className="paper-actions">
                  <button className={!productionReply ? "btn-secondary" : "paper-link"} onClick={() => setProductionReply(false)}>{l("询问论文", "Ask about paper")}</button>
                  <button className={productionReply ? "btn-secondary" : "paper-link"} onClick={() => setProductionReply(true)}>{l("回答项目问题", "Answer production question")}</button>
                </div>
                {productionReply && <div className="paper-chips">
                  {task.question.options.map((o, i) => (
                    <button key={i} onClick={() => send(o)}>{o}</button>
                  ))}
                </div>}
              </>
            )}
            {currentRun && (
              <details className="paper-run-log">
                <summary>{l("运行", "Run")} {currentRun.id.slice(0, 8)} · {currentRun.events.length} {l("条事件", "events")}</summary>
                <ol>
                  {currentRun.events.map((event, index) => (
                    <li key={index}>
                      <strong>{paperProgressText(event.status, locale)}</strong> · {paperProgressText(event.progress, locale)}
                      <small>{new Date(event.at).toLocaleString()}</small>
                    </li>
                  ))}
                </ol>
              </details>
            )}
            {running && (
              <button className="paper-link paper-cancel-action" onClick={() => execute("cancel", { ref: task.job })}>
                取消本次分析
              </button>
            )}
            {!running && inputsChanged && !task.proposal && (
              <button className="btn-secondary" onClick={() => execute("reanalyze")}>
                使用更新后的文件重新分析
              </button>
            )}
            {["cancelled", "failed"].includes(task.status ?? "") && (
              <button className="btn-primary" onClick={() => execute("retry")}>
                重新尝试分析
              </button>
            )}
          </div>
        )}
        {task.proposal && (
          <button className="btn-secondary" onClick={review}>{l("查看变更 →", "Review changes →")}
          </button>
        )}
      </div>
      <div className="paper-compose">
        {sendError && <p role="alert">{sendError}</p>}
        {editScenario && (
          <button className="paper-link ps-suggest" disabled={!question.trim() || sending || loadingHistory}
            onClick={() => send(question, true)}>生成情景方案</button>
        )}
        {task.remote && !running && !task.proposal && (
          <button className="paper-link" onClick={upload}>{l("＋ 添加补充文件", "＋ Attach supplement")}
          </button>
        )}
        {!task.remote && !task.proposal && (
          <div className="paper-chips">
            {[
              task.demo ? "Why 3 families?" : "Missing inputs?",
              "Set interest rate to 8%",
              ...(task.demo ? ["Use 8000 hours"] : []),
            ].map((q) => (
              <button key={q} onClick={() => send(q)}>
                {q}
              </button>
            ))}
          </div>
        )}
        <div className="paper-input">
          <textarea
            aria-label={l("消息", "Message")}
            disabled={loadingHistory || sending || (productionReply && (running || !!task.proposal))}
            value={question}
            rows={3}
            onChange={(e) => write(e.target.value)}
            placeholder={
              task.proposal
                ? l("请先接受或拒绝这些变更", "Accept or reject the changes first")
                : task.question && productionReply
                  ? l("请选择一项或输入回答…", "Choose an option or type your answer…")
                  : editScenario ? "询问论文，或描述修改后点「生成情景方案」，例如将折现率改为 8%。"
                  : l("询问论文内容、证据或运行状态…", "Ask about the paper, evidence or run status…")
            }
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                send(question);
              }
            }}
          />
          <button
            className="btn-primary"
            disabled={loadingHistory || sending || (productionReply && (running || !!task.proposal)) || !question.trim()}
            aria-label={l("发送", "Send")}
            onClick={() => send(question)}
          >
            ↑
          </button>
        </div>
      </div>
    </section>
  );
}

type Popup = "Prompt" | "JSON template" | "Save method" | "Add to project" | "My Prompts" | "My Skills";
type Attachment = { file?: File; name: string; url: string; markdown?: string };
const example = { name: sampleFile, url: sampleUrl };
export default function PaperPage({
  standalone = false,
  onBack,
  onImported,
}: {
  standalone?: boolean;
  onBack: () => void;
  onImported: (o: ProjectOverview) => void;
}) {
  const { locale } = useLocale();
  const l = (zh: string, en: string) => tr(locale, zh, en);
  const [scenarios, openScenarios] = useState(standalone);
  const [supplements, setSupplements] = useState<File[]>([]);
  const [library, setLibrary] = useState(readLibrary);
  const [backend, connect] = useState<History>();
  const [mode, setMode] = useState("auto");
  const [base, setBase] = useState("");
  const [id, open] = useState(() => new URLSearchParams(location.search).get("paperTask") || "");
  const [source, attach] = useState<Attachment>();
  const [files, setFiles] = useState<Record<string, Attachment>>({});
  const [method, choose] = useState(platform);
  const [instructions, describe] = useState("");
  const [panel, show] = useState("Cases");
  const [editor, setEditor] = useState<{
    taskId: string; base: string; query: string; rows?: ScenarioChange[]; pending?: boolean;
  }>();
  const [popup, dialog] = useState<Popup>();
  const [error, warn] = useState("");
  const [stored, setStored] = useState(true);
  const [notice, notify] = useState("");
  const [busy, wait] = useState(false);
  const [width, resize] = useState(43);
  const [setup, setSetup] = useState(() => new URLSearchParams(location.search).get("setup"));
  useEffect(() => {
    function restore() {
      const query = new URLSearchParams(location.search);
      open(query.get("paperTask") || "");
      setSetup(query.get("setup"));
    }
    window.addEventListener("popstate", restore);
    return () => window.removeEventListener("popstate", restore);
  }, []);
  const urls = useRef<string[]>([]);
  const picker = useRef<HTMLInputElement>(null);
  const task = backend?.tasks.find((t) => t.id === id) ?? library.tasks.find((t) => t.id === id);
  const activeVersion = task?.versions.at(-1);
  const activeVersionId = activeVersion?.id ?? "";
  const editing = task && editor?.taskId === task.id ? editor : undefined;
  const scenarioBase = task?.versions.find(v => v.id === editing?.base);
  const regionalEligible = !!(
    !editing && task?.remote && task.status === "completed" && !task.proposal && !task.question &&
    activeVersion?.id && activeVersion.validation?.structure && activeVersion.validation.calculated
  );
  const caseId = `paper-${id}-${activeVersionId}`;
  const currentMethod = task?.method ?? method;
  const doc = task?.files?.[0];
  const docRoot = base + "/paper-projects/" + id + "/files/";
  const currentSource = doc
    ? { name: doc.name, url: docRoot + doc.id }
    : task?.demo
      ? example
      : files[id];
  const automated = mode !== "manual" && source?.url !== sampleUrl;
  const live = backend?.codex && automated;
  const methods = [...(backend?.methods ?? []), ...library.methods];
  const tasks = [...(backend?.tasks ?? []), ...library.tasks];
  const sync = useCallback((next: Task) => {
    connect(
      (prev) =>
        prev && {
          ...prev,
          tasks: prev.tasks.map((t) =>
            t.id === next.id && Number(next.rev) >= Number(t.rev) ? next : t,
          ),
        },
    );
  }, []);
  useEffect(() => {
    let active = true;
    Promise.all([getBase(), request<History>("/paper-projects")])
      .then(([url, data]) => {
        if (!active || !data.template) return;
        setBase(url);
        connect(data);
        choose((old) => (old.id === "default" ? data.template : old));
      })
      .catch(() => {
        if (active) warn("Paper API unavailable. Local preview only.");
      });
    return () => {
      active = false;
    };
  }, []);
  const backgroundJobs = backend?.tasks
    .filter((t) => t.status === "running" && t.id !== id)
    .map((t) => t.id)
    .join(",");
  useEffect(() => {
    if (!backgroundJobs) return;
    const close = backgroundJobs.split(",").map((key) => watch(key, sync, notify));
    return () => close.forEach((fn) => fn());
  }, [backgroundJobs, sync]);
  const isRemote = task?.remote;
  useEffect(() => {
    if (!isRemote) return;
    return watch(id, sync, notify);
  }, [isRemote, id, task?.job, sync]);
  async function editScenario(query = "", row?: ScenarioChange) {
    if (!task || !activeVersionId || editing) return;
    const draft = { taskId: task.id, base: activeVersionId, query, pending: !!query, rows: row ? [row] : undefined };
    setEditor(draft);
    if (!query) return;
    try {
      const result = await action<{ changes: ScenarioChange[] }>(task, "scenario_draft", {
        ref: activeVersionId, text: query,
      });
      setEditor(current => current === draft ? { ...draft, pending: false, rows: result.changes } : current);
    } catch (e) {
      setEditor(current => current === draft ? undefined : current);
      throw e;
    }
  }

  async function execute(op: string, data?: object) {
    if (!task) return false;
    warn("");
    try {
      const next = await action(task, op, data);
      sync(next);
      if (next.proposal) show("Changes");
      if (op === "accept" || op === "reject") show(next.versions.length ? "Parameters" : "Cases");
      return true;
    } catch (e) {
      warn(String(e));
      request<Task>("/paper-projects/" + id)
        .then(sync)
        .catch(() => {});
      return false;
    }
  }
  useEffect(() => {
    const all = urls.current;
    return () => all.forEach((url) => URL.revokeObjectURL(url));
  }, []);
  useEffect(() => {
    try {
      localStorage.setItem(storageKey, JSON.stringify(library));
      setStored(true);
    } catch {
      setStored(false);
    }
  }, [library]);
  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => notify(""), 3000);
    return () => clearTimeout(timer);
  }, [notice]);
  function switchTask(next = "") {
    if (editing && !window.confirm("离开将放弃未保存的情景修改，确定继续吗？")) return;
    setEditor(undefined);
    open(next);
    setSetup(null);
    setSupplements([]);
    attach(undefined);
    show("Cases");
    describe("");
    dialog(undefined);
    warn("");
    wait(false);
    history.replaceState(null, "", next ? "?paperTask=" + encodeURIComponent(next) : "?paperAnalysis=1");
  }
  function change(next: Task) {
    setLibrary((prev) => ({ ...prev, tasks: prev.tasks.map((t) => (t.id === next.id ? next : t)) }));
  }
  function propose(version: Version) {
    if (!task || task.proposal) return;
    if (task.remote) {
      if (version.id) void execute("restore", { ref: version.id });
      else void execute("edit", { text: version.title, project: version.project });
      return;
    }
    change({ ...task, proposal: version });
    show("Changes");
  }
  function decide(accept: boolean) {
    if (!task?.proposal) return;
    if (task.remote) {
      void execute(accept ? "accept" : "reject", { ref: task.proposal.id });
      return;
    }
    const versions = accept ? [...task.versions, task.proposal] : task.versions;
    const text = accept
      ? "Saved version " + versions.length + " · " + task.proposal.title
      : "Changes discarded. The previous version is still active.";
    change({ ...task, versions, proposal: undefined, messages: [...task.messages, { text }] });
    show("Parameters");
  }
  async function selectFile(file?: File) {
    if (!file) return;
    warn("");
    if (task?.remote) {
      const form = new FormData();
      form.set("file", file);
      try {
        sync(await request<Task>("/paper-projects/" + id + "/files", form));
      } catch (e) {
        warn(String(e));
      }
      return;
    }
    if (!/\.(pdf|md|markdown)$/i.test(file.name)) {
      warn("Choose a PDF or Markdown file.");
      return;
    }
    try {
      const isPDF = /\.pdf$/i.test(file.name);
      if (!file.size || file.size > 100 * 1024 * 1024)
        throw Error("Choose a nonempty file up to 100 MB.");
      if (isPDF && !(await file.slice(0, 1024).text()).includes("%PDF-"))
        throw Error("Invalid PDF header.");
      if (task && file.name !== task.file) throw Error("Please reattach " + task.file);
      const url = URL.createObjectURL(
        new Blob([file], { type: isPDF ? "application/pdf" : "text/plain" }),
      );
      urls.current.push(url);
      const a = { file, name: file.name, url, markdown: isPDF ? undefined : await file.text() };
      if (id) setFiles((prev) => ({ ...prev, [id]: a }));
      else attach(a);
    } catch (err) {
      warn(String(err));
    }
  }
  async function start() {
    if (!source || (automated && !live)) return;
    wait(true);
    warn("");
    try {
      if (live && source.file) {
        const form = new FormData();
        form.set("file", source.file);
        supplements.forEach((file) => form.append("supplements", file));
        form.set("mode", mode);
        form.set("instructions", instructions.trim());
        let chosen = method;
        if (library.methods.some((m) => m.id === method.id)) {
          chosen = await request<Method>("/paper-projects/methods", method);
          connect((prev) => prev && { ...prev, methods: [chosen, ...prev.methods] });
          choose(chosen);
        }
        form.set("method", chosen.id);
        const next = await request<Task>("/paper-projects", form);
        connect((prev) => prev && { ...prev, tasks: [next, ...prev.tasks] });
        switchTask(next.id);
      } else {
        const next = newTask(source.name, source.url === sampleUrl, method, instructions.trim());
        setFiles((prev) => ({ ...prev, [next.id]: source }));
        setLibrary((prev) => ({ ...prev, tasks: [next, ...prev.tasks] }));
        switchTask(next.id);
      }
    } catch (e) {
      warn(String(e));
    } finally {
      wait(false);
    }
  }
  if (setup) {
    const version = task?.versions.find(v => v.id === setup);
    if (task?.remote && task.status === "completed" && !task.proposal && !task.question &&
        version?.validation?.structure && version.validation.calculated) {
      return <BatchSetup key={task.id + setup} task={task} version={version}
        edit={row => {
          history.replaceState(null, "", "?paperTask=" + task.id);
          setSetup(null);
          setEditor({ taskId: task.id, base: setup, query: "", rows: [row] });
        }} />;
    }
    return <div className="paper"><div className="lcop-stage">
      {!backend && !error ? <p role="status">{l("正在读取论文版本…", "Loading paper version…")}</p> :
        <p role="alert">{error || l("此论文版本不可用或尚未通过审核。请返回论文分析核对。", "Paper version unavailable or awaiting review.")}</p>}
      <a href={task ? "?paperTask=" + task.id : "?paperAnalysis=1"}>{l("返回论文分析", "Back to paper analysis")}</a>
    </div></div>;
  }
  if (scenarios)
    return (
      <Scenarios
        task={task}
        standalone={standalone}
        close={standalone ? onBack : () => openScenarios(false)}
      />
    );
  const methodList = methods.filter((m) =>
    popup === "My Prompts" ? m.kind === "Prompt" : m.kind === "Skill",
  );
  return (
    <div className="paper">
      <input
        ref={picker}
        type="file"
        hidden
        accept={task?.remote ? ".pdf,.md,.markdown,.csv,.txt" : ".pdf,.md,.markdown"}
        onChange={(e) => {
          void selectFile(e.target.files?.[0]);
          e.target.value = "";
        }}
      />
      <header className="paper-toolbar">
        <div className="paper-toolbar-inner">
          <div className="paper-actions paper-header-main">
            <nav className="paper-breadcrumb" aria-label={l("页面路径", "Breadcrumb")}>
              <i className="breadcrumb-mark" aria-hidden="true" />
              <a className="paper-brand" href="/">{l("项目", "Project")}</a>
              <span aria-hidden="true">›</span>
              <strong className="paper-page-title" aria-current="page">{l("论文分析", "Paper analysis")}</strong>
            </nav>
            {task?.remote && <button className="paper-topbar-action" disabled={!regionalEligible}
              onClick={() => {
                history.replaceState(null, "", "?paperTask=" + task.id);
                history.pushState(null, "", setupUrl(caseId, [2024]));
                setSetup(activeVersionId);
              }}>
              {l("自动区域分析", "Automatic regional analysis")}
            </button>}
          </div>
        </div>
      </header>
      {!stored && (
        <p role="alert">Local storage is unavailable or full. Export your draft before leaving.</p>
      )}
      {error && <p role="alert">{error}</p>}
      {notice && (
        <div className="paper-notice" role="status">
          {notice}
        </div>
      )}
      <div className="paper-grid">
        <aside className="card paper-side">
            <button className="btn-primary" onClick={() => switchTask()}>
              {l("＋ 新建提取", "＋ New extraction")}
            </button>
            {task && (
              <>
                <h3>{l("源文件", "Source file")}</h3>
                <button className="paper-item" onClick={() => show("Source")}>
                  {task.file}
                </button>
                {task.files?.slice(1).map((f) => (
                  <a key={f.id} href={docRoot + f.id} target="_blank" rel="noreferrer">
                    {f.name} ↗
                  </a>
                ))}
                <h3>{l("模板", "Template")}</h3>
                <button className="paper-item" onClick={() => show("Template")}>
                  {task.method.name}
                </button>
              </>
            )}
            <h3>{l("历史记录", "History")}</h3>
            <div className="paper-history">
              {!tasks.length && <p>{l("已保存的草稿会显示在这里。", "Your saved drafts will appear here.")}</p>}
              {tasks.map((t) => (
                <div key={t.id} className="paper-record">
                  <button
                    className={"paper-item " + (t.id === id ? "chosen" : "")}
                    onClick={() => switchTask(t.id)}
                  >
                    {t.demo ? "BREX · Battery recycling" : t.file}
                    <small>
                      {t.status && t.status + " · "}v{t.versions.length} ·{" "}
                      {new Date(t.created).toLocaleString("en-GB", {
                        dateStyle: "short",
                        timeStyle: "short",
                      })}
                    </small>
                  </button>
                  <button
                    className="paper-link"
                    title={l("删除草稿", "Delete draft")}
                    aria-label={l("删除草稿 ", "Delete draft ") + t.file}
                    onClick={async () => {
                      if (
                        !confirm(
                          "Remove the saved draft, conversation and revisions for " + t.file + "?",
                        )
                      )
                        return;
                      if (t.remote) {
                        try {
                          await request("/paper-projects/" + t.id, undefined, true);
                        } catch (e) {
                          warn(String(e));
                          return;
                        }
                        connect(
                          (prev) => prev && { ...prev, tasks: prev.tasks.filter((x) => x.id !== t.id) },
                        );
                      } else
                        setLibrary((prev) => ({
                          ...prev,
                          tasks: prev.tasks.filter((x) => x.id !== t.id),
                        }));
                      if (t.id === id) switchTask();
                    }}
                  >
                    ×
                  </button>
                </div>
              ))}
            </div>
            <div className="paper-methods">
              {(["My Prompts", "My Skills"] as const).map((m) => (
                <button key={m} className="paper-row paper-item" onClick={() => dialog(m)}>
                  {m}
                  <span>›</span>
                </button>
              ))}
            </div>
        </aside>
        {!task ? (
          <section className="card paper-start">
            <div>
              <div className="paper-flow-steps" aria-label={l("分析流程", "Analysis workflow")}>
                <span className="active">1 · {l("上传论文", "Upload paper")}</span>
                <span>2 · {l("提取并补全路线", "Extract and complete routes")}</span>
                <span>3 · {l("校验并导出 project.json", "Verify and export project.json")}</span>
              </div>
              <h2>{l("从论文构建可运行的 Tea Audit Agent 项目", "Build a runnable Tea Audit Agent project from a paper")}</h2>
              {backend && !backend.codex && (
                <p role="alert">{l("未检测到 Tea Audit Agent。请检查后端的 Tea Audit Agent 服务配置。", "Tea Audit Agent was not found. Check the Tea Audit Agent provider configuration in the backend.")}</p>
              )}
              <p>
                {backend?.codex
                  ? l("Tea Audit Agent 会识别完整技术路线、构建项目、依据有记录的假设补齐缺失输入，并对每条路线运行计算校验。", "Tea Audit Agent identifies complete technology routes, builds the Tea Audit Agent project, fills missing inputs with documented assumptions, then runs Tea Audit Agent for every route.")
                  : l("本地预览 · 可查看 BREX 示例，或打开文件进行手动检查。", "Local preview · Explore BREX or open a file for manual review.")}
              </p>
              <div
                className="paper-drop"
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault();
                  if (!busy) void selectFile(e.dataTransfer.files[0]);
                }}
              >
                <svg
                  width="42"
                  height="46"
                  viewBox="0 0 42 46"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <path d="M6 2h20l10 10v30H6z M26 2v11h10 M13 20h16M13 26h16M13 32h10" />
                </svg>
                <strong>{source?.name || l("将论文拖放到此处", "Drop your paper here")}</strong>
                <small>
                  {!source
                    ? l("PDF 或 Markdown · 最大 100 MB", "PDF or Markdown · Up to 100 MB")
                    : source.url === sampleUrl
                      ? l("已保存的 BREX 提取结果 · 3 个路线族", "Saved BREX extraction · 3 route families")
                      : live
                        ? l("Tea Audit Agent · 文档分析", "Tea Audit Agent · Document analysis")
                        : l("本地文件 · 不调用模型", "Local file · No model call")}
                </small>
                <div className="paper-actions">
                  <button
                    className="btn-secondary"
                    disabled={busy}
                    onClick={() => picker.current?.click()}
                  >
                    {source ? l("更换文件", "Change file") : l("选择文件", "Choose file")}
                  </button>
                  {source?.url !== sampleUrl && (
                    <button
                      className="paper-link"
                      disabled={busy}
                      onClick={() => {
                        warn("");
                        attach(example);
                      }}
                    >{l("查看 BREX 离线示例 →", "View offline BREX example →")}
                    </button>
                  )}
                </div>
              </div>
              {source?.url !== sampleUrl && (
                <details className="paper-advanced">
                  <summary>{l("高级提取选项", "Advanced extraction options")}</summary>
                  {live && (
                    <label>
                      {l("补充文件（可选）", "Supplementary files (optional)")}
                      <input
                        type="file"
                        multiple
                        accept=".pdf,.md,.markdown,.txt,.csv"
                        disabled={busy}
                        onChange={(e) => setSupplements(Array.from(e.target.files ?? []))}
                      />
                    </label>
                  )}
                  <label htmlFor="paper-mode">{l("提取模式", "Extraction mode")}</label>
                  <select
                    id="paper-mode"
                    disabled={busy}
                    value={mode}
                    onChange={(e) => setMode(e.target.value)}
                  >
                    <option value="auto">{l("Tea Audit Agent · 自主提取", "Tea Audit Agent · Autonomous extraction")}</option>
                    <option value="cooperative">{l("Tea Audit Agent · 关键决策时询问", "Tea Audit Agent · Ask about important decisions")}</option>
                    <option value="manual">{l("手动草稿 · 离线", "Manual draft · Offline")}</option>
                    <option value="strict">{l("Tea Audit Agent · 仅使用论文数据及换算", "Tea Audit Agent · Paper values and conversions only")}</option>
                  </select>
                  <div className="paper-row">
                    <label htmlFor="paper-method">{l("提取模板", "Extraction template")}</label>
                    <div className="paper-actions">
                      <button className="paper-link" onClick={() => dialog("Prompt")}>{l("查看提示词", "View prompt")}</button>
                      <button className="paper-link" onClick={() => dialog("JSON template")}>{l("查看 JSON 模板", "View JSON template")}</button>
                    </div>
                  </div>
                  <select
                    id="paper-method"
                    value={method.id}
                    disabled={busy}
                    onChange={(e) => choose(methods.find((m) => m.id === e.target.value) ?? backend?.template ?? platform)}
                  >
                    <option value="default">{l("Tea Audit Agent 默认模板", "Tea Audit Agent default")}</option>
                    {methods.map((m) => <option key={m.id} value={m.id}>{m.kind} · {m.name}</option>)}
                  </select>
                  <label htmlFor="paper-notes">{l("补充说明", "Additional instructions")} <small>{l("（可选）", "(optional)")}</small></label>
                  <textarea
                    id="paper-notes"
                    rows={3}
                    disabled={busy}
                    placeholder={l("例如，仅保留论文中报告的完整技术路线。", "For example, preserve only complete routes reported in the paper.")}
                    value={instructions}
                    onChange={(e) => describe(e.target.value)}
                  />
                </details>
              )}
              <div className="paper-row">
                <p>
                  {live
                    ? l("Tea Audit Agent 可根据本机设置运行命令、读写文件和使用网络搜索。论文内容与指令会发送至您配置的服务提供方，请仅使用可信输入。", "Tea Audit Agent can run commands, read and write files, and use web search under your local settings. Paper content and instructions go to your configured provider. Use trusted inputs only.")
                    : l("本地预览 · 不调用模型。", "Local preview · No model calls.")}
                </p>
                <button className="btn-primary" disabled={!source || busy || (automated && !live)} onClick={start}>
                  {busy
                    ? "正在准备分析…"
                    : source?.url === sampleUrl
                      ? l("打开示例分析", "Open example analysis")
                      : mode === "manual"
                        ? l("创建手动草稿", "Create manual draft")
                        : l("开始论文分析", "Start paper analysis")}
                </button>
              </div>
            </div>
          </section>
        ) : (
          <div
            className="paper-split"
            key={id}
            style={{ gridTemplateColumns: width + "% 14px minmax(0,1fr)" }}
          >
            <Assistant
              editScenario={regionalEligible ? editScenario : undefined}
              execute={execute}
              upload={() => picker.current?.click()}
              task={task}
              change={change}
              review={() => show("Changes")}
            />
            <div
              className="paper-divider"
              role="separator"
              aria-label="Resize conversation"
              aria-orientation="vertical"
              aria-valuenow={width}
              aria-valuemin={32}
              aria-valuemax={55}
              tabIndex={0}
              onPointerDown={(e) => e.currentTarget.setPointerCapture(e.pointerId)}
              onPointerMove={(e) => {
                if (e.currentTarget.hasPointerCapture(e.pointerId)) {
                  const bounds = e.currentTarget.parentElement!.getBoundingClientRect();
                  resize(Math.min(55, Math.max(32, ((e.clientX - bounds.left) * 100) / bounds.width)));
                }
              }}
              onKeyDown={(e) => {
                if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
                  e.preventDefault();
                  resize(Math.min(55, Math.max(32, width + (e.key === "ArrowRight" ? 2 : -2))));
                }
              }}
            />
            {editing && scenarioBase ? editing.pending ? (
              <section className="card paper-results paper-head" role="status">
                <span className="paper-loading-ring" /> {l("正在解析情景要求…", "Parsing scenario request…")}
                <button className="paper-link" onClick={() => setEditor(undefined)}>取消修改</button>
              </section>
            ) : <ScenarioEditor
              key={editing.base}
              task={task}
              base={scenarioBase}
              query={editing.query}
              initialRows={editing.rows}
              selectBase={base => setEditor({taskId: task.id, base, query: ""})}
              cancel={() => setEditor(undefined)}
              saved={next => {
                sync(next);
                setEditor(current => current === editing ? undefined : current);
                show("Cases");
              }}
            /> : <Results
              editScenario={regionalEligible ? row => void editScenario("", row) : undefined}
              task={task}
              panel={panel}
              show={show}
              propose={propose}
              decide={decide}
              source={currentSource}
              reattach={() => picker.current?.click()}
            />}
          </div>
        )}
      </div>
      {popup && (
        <Dialog title={popup} close={() => dialog(undefined)}>
          {(popup === "Prompt" || popup === "JSON template") && (
            <pre>{popup === "Prompt" ? currentMethod.text : schema}</pre>
          )}
          {popup === "Save method" && task && (
            <SaveMethod
              task={task}
              save={async (m) => {
                if (task.remote) {
                  try {
                    m = await request<Method>("/paper-projects/methods", m);
                  } catch (e) {
                    warn(String(e));
                    dialog(undefined);
                    return;
                  }
                  connect((prev) => prev && { ...prev, methods: [m, ...prev.methods] });
                } else setLibrary((prev) => ({ ...prev, methods: [m, ...prev.methods] }));
                choose(m);
                dialog(undefined);
                notify(m.kind + (task.remote ? " saved on server." : " saved to this browser."));
              }}
            />
          )}
          {popup === "Add to project" && task && <AddCases task={task} onImported={onImported} />}
          {(popup === "My Prompts" || popup === "My Skills") && (
            <div className="paper-stack">
              {!methodList.length && (
                <p>Open a draft and choose Save as… to create your first personal method.</p>
              )}
              {methodList.map((m) => (
                <details key={m.id}>
                  <summary>{m.name}</summary>
                  <pre>{m.text}</pre>
                  <div className="paper-actions">
                    <button
                      className="btn-primary"
                      onClick={() => {
                        choose(m);
                        switchTask();
                      }}
                    >
                      Use in new extraction
                    </button>
                    <button
                      className="btn-secondary"
                      onClick={() => download(m.kind === "Skill" ? "SKILL.md" : "prompt.md", m.text)}
                    >
                      Download
                    </button>
                    <button
                      className="paper-link"
                      onClick={async () => {
                        if (confirm("Delete this saved method?")) {
                          if (backend?.methods.some((x) => x.id === m.id)) {
                            try {
                              await request("/paper-projects/methods/" + m.id, undefined, true);
                            } catch (e) {
                              warn(String(e));
                              dialog(undefined);
                              return;
                            }
                            connect(
                              (prev) =>
                                prev && { ...prev, methods: prev.methods.filter((x) => x.id !== m.id) },
                            );
                          } else
                            setLibrary((prev) => ({
                              ...prev,
                              methods: prev.methods.filter((x) => x.id !== m.id),
                            }));
                          if (method.id === m.id) choose(backend?.template ?? platform);
                        }
                      }}
                    >
                      Delete
                    </button>
                  </div>
                </details>
              ))}
            </div>
          )}
        </Dialog>
      )}
    </div>
  );
}
