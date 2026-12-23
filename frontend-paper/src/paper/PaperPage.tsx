import { useState, useEffect, useRef, useCallback } from "react";
import type { ReactNode } from "react";
import { request, action, watch, askAssistant, getAssistantMessages, regionalPreflight, startRegionalBatch, type AssistantMessage, type History, type RegionalPreflight, type RegionalBatchRequest } from "./api";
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
  pretty,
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
import RegionalDiagnostics from "./RegionalDiagnostics";
import Scenarios from "../scenarios/Scenarios";
import "./paper.css";

function Dialog({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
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
        <button className="paper-link" aria-label="Close" onClick={close}>
          ✕
        </button>
      </div>
      {children}
    </dialog>
  );
}

function isAssistantMessage(message: Message | AssistantMessage): message is AssistantMessage {
  return "role" in message && typeof message.role === "string";
}

function SaveMethod({ task, save }: { task: Task; save: (method: Method) => void }) {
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
          aria-label="Method name"
          placeholder="Method name"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <select aria-label="Method type" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option>Prompt</option>
          <option>Skill</option>
        </select>
      </div>
      <p>Select reusable rules and requests. Remove paper-specific assumptions before saving.</p>
      {task.remote && (
        <button
          className="btn-secondary"
          disabled={generating || !!task.proposal || task.status === "running"}
          onClick={distill}
        >
          {generating ? "Drafting…" : "Copy requests from conversation"}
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
        <summary>Edit base instructions</summary>
        <textarea rows={7} value={base} onChange={(e) => edit(e.target.value)} />
      </details>
      <textarea
        rows={generating || notes ? 7 : 2}
        placeholder="Additional rules or workflow steps"
        value={notes}
        onChange={(e) => setNotes(e.target.value)}
      />
      <details>
        <summary>Preview {kind}</summary>
        <pre>{text}</pre>
      </details>
      {kind === "Skill" && <p>Skills are stored as instruction drafts. Scripts are not executed.</p>}
      <button
        className="btn-primary"
        disabled={generating || !name.trim() || !text}
        onClick={() => save({ name: name.trim(), kind, text, id: crypto.randomUUID() })}
      >
        Save method
      </button>
    </div>
  );
}

function AddCases({ task, onImported }: { task: Task; onImported: (o: ProjectOverview) => void }) {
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
      verified("Selected cases passed the OpenPyTEA calculation check.");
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
        Add complete cases as plants in the current project. To compare regional LCOP, close this dialog
        and choose Apply scenarios. You can use a draft before importing it.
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
            <small>{gaps.length ? "Incomplete · " + gaps.join(", ") : "Ready for validation"}</small>
          </label>
        );
      })}
      {error && <p role="alert">{error}</p>}
      {task.remote && (
        <button className="btn-secondary" disabled={!selected.length || busy} onClick={validate}>
          Validate without importing
        </button>
      )}
      {checked && <p role="status">{checked}</p>}
      <button className="btn-primary" disabled={!selected.length || busy} onClick={confirm}>
        {busy ? "Validating…" : "Add selected cases (" + selected.length + ")"}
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
        const result = await askAssistant(task.id, q);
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
        <h2>Extraction assistant</h2>
        <span className="paper-tag">{task.remote ? "Paper Assistant · Responses API" : "Simulated"}</span>
      </div>
      <div className="paper-messages" ref={list} aria-live="polite">
        <div className="paper-file">
          {task.file}
          <small>
            {task.remote
              ? "Paper Assistant answers from the paper and saved run records. Codex CLI is used by the production workflow."
              : task.demo
                ? "BREX · Saved extraction"
                : "Local file · Manual draft"}
          </small>
        </div>
        {(task.remote ? assistantMessages : task.messages).map((m, i) => (
          <div key={isAssistantMessage(m) ? m.id : i} className={(isAssistantMessage(m) ? m.role === "user" : m.user) ? "paper-user" : "paper-answer"}>
            <strong>{(isAssistantMessage(m) ? m.role === "user" : m.user) ? "You" : "Assistant"}</strong>
            <div>{m.text}</div>
            {isAssistantMessage(m) && !!m.citations?.length && (
              <small className="paper-citations">Sources · {m.citations.map((source) =>
                [source.path || source.file || source.id, source.page ? "p. " + source.page : ""].filter(Boolean).join(" · ")
              ).join("; ")}</small>
            )}
          </div>
        ))}
        {task.remote && loadingHistory && <p role="status">Loading conversation…</p>}
        {task.remote && (
          <div className="paper-evidence" role="status">
            <strong>{task.progress}</strong>
            {task.question && (
              <>
                <p>{task.question.text}</p>
                <div className="paper-actions">
                  <button className={!productionReply ? "btn-secondary" : "paper-link"} onClick={() => setProductionReply(false)}>Ask about paper</button>
                  <button className={productionReply ? "btn-secondary" : "paper-link"} onClick={() => setProductionReply(true)}>Answer production question</button>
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
                <summary>Run {currentRun.id.slice(0, 8)} · {currentRun.events.length} events</summary>
                <ol>
                  {currentRun.events.map((event, index) => (
                    <li key={index}>
                      <strong>{event.status}</strong> · {event.progress}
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
          <button className="btn-secondary" onClick={review}>
            Review changes →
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
          <button className="paper-link" onClick={upload}>
            ＋ Attach supplement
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
            aria-label="Message"
            disabled={loadingHistory || sending || (productionReply && (running || !!task.proposal))}
            value={question}
            rows={3}
            onChange={(e) => write(e.target.value)}
            placeholder={
              task.proposal
                ? "Accept or reject the changes first"
                : task.question && productionReply
                  ? "Choose an option or type your answer…"
                  : editScenario ? "询问论文，或描述修改后点「生成情景方案」，例如将折现率改为 8%。"
                  : "Ask about the paper, evidence or run status…"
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
            aria-label="Send"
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
const REGIONAL_YEARS = [2021, 2022, 2023, 2024];
const dismissedRegionalKey = (key: string) => "openpytea.paper.regional-dismissed." + key;
function regionalAutoDismissed(key: string, current: string) {
  if (!key) return false;
  if (current === key) return true;
  try {
    return sessionStorage.getItem(dismissedRegionalKey(key)) === "1";
  } catch {
    return false;
  }
}
export default function PaperPage({
  standalone = false,
  onBack,
  onImported,
}: {
  standalone?: boolean;
  onBack: () => void;
  onImported: (o: ProjectOverview) => void;
}) {
  const [scenarios, openScenarios] = useState(standalone);
  const [supplements, setSupplements] = useState<File[]>([]);
  const [library, setLibrary] = useState(readLibrary);
  const [backend, connect] = useState<History>();
  const [mode, setMode] = useState("auto");
  const [base, setBase] = useState("");
  const [id, open] = useState("");
  const [source, attach] = useState<Attachment>();
  const [files, setFiles] = useState<Record<string, Attachment>>({});
  const [collapsed, collapse] = useState(false);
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
  const [regionalYears, setRegionalYears] = useState<number[]>([2024]);
  const [approvedCheck, approveCheck] = useState<RegionalPreflight>();
  const [regionalCheck, setRegionalCheck] = useState<RegionalPreflight>();
  const [regionalChecking, setRegionalChecking] = useState(false);
  const [regionalError, setRegionalError] = useState("");
  const [regionalSubmitting, setRegionalSubmitting] = useState(false);
  const [regionalCountdown, setRegionalCountdown] = useState<number | null>(null);
  const [regionalRetry, setRegionalRetry] = useState(0);
  const autoDismissed = useRef("");
  const regionalLaunchKey = useRef("");
  const regionalYearsKey = [...regionalYears].sort((a, b) => a - b).join(",");
  const urls = useRef<string[]>([]);
  const picker = useRef<HTMLInputElement>(null);
  const task = backend?.tasks.find((t) => t.id === id) ?? library.tasks.find((t) => t.id === id);
  const activeVersion = task?.versions.at(-1);
  const regionalTaskId = task?.id ?? "";
  const activeVersionId = activeVersion?.id ?? "";
  const scenario = activeVersion?.validation?.scenario;
  const isScenario = !!scenario;
  const editing = task && editor?.taskId === task.id ? editor : undefined;
  const scenarioBase = task?.versions.find(v => v.id === editing?.base);
  const regionalVersionKey = task?.remote && activeVersion?.id ? `${task.id}:${activeVersion.id}` : "";
  const regionalEligible = !!(
    !editing && task?.remote && task.status === "completed" && !task.proposal && !task.question &&
    activeVersion?.id && activeVersion.validation?.structure && activeVersion.validation.calculated
  );
  const currentRegionalCheck = regionalCheck &&
    regionalCheck.paper === `paper-${regionalTaskId}-${activeVersionId}` &&
    [...regionalCheck.years].sort((a, b) => a - b).join(",") === regionalYearsKey
    ? regionalCheck
    : undefined;
  const requiresConsent = currentRegionalCheck?.variation?.some(v => v.level === "none");
  const regionalCanStart = !!(
    (!requiresConsent || approvedCheck === currentRegionalCheck) &&
    regionalEligible && regionalYears.length && currentRegionalCheck?.ready && !regionalChecking && !regionalSubmitting
  );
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
  useEffect(() => {
    if (autoDismissed.current && autoDismissed.current !== regionalVersionKey)
      autoDismissed.current = "";
    if (regionalLaunchKey.current && !regionalLaunchKey.current.startsWith(regionalVersionKey + ":"))
      regionalLaunchKey.current = "";
  }, [regionalVersionKey]);
  useEffect(() => {
    setRegionalCountdown(null);
    setRegionalCheck(undefined);
    setRegionalError("");
    if (!regionalEligible || !regionalVersionKey || !regionalYears.length) {
      setRegionalChecking(false);
      return;
    }
    let active = true;
    setRegionalChecking(true);
    const body: RegionalBatchRequest = {
      paper_task_id: regionalTaskId,
      version_id: activeVersionId,
      years: regionalYearsKey.split(",").map(Number),
      samples: 2000,
    };
    regionalPreflight(body)
      .then((result) => {
        if (!active) return;
        setRegionalCheck(result);
        if (
          !isScenario && result.ready &&
          result.variation?.length === regionalYears.length && result.variation.every(v => v.level === "full") &&
          result.economic_mapping?.api_suggested === 0 &&
          result.economic_mapping?.paper_fallback === 0 &&
          result.economic_mapping?.paper_migration === 0 &&
          result.economic_mapping?.quote_coverage === 1 &&
          !regionalAutoDismissed(regionalVersionKey, autoDismissed.current)
        )
          setRegionalCountdown(30);
      })
      .catch((e: unknown) => {
        if (active) setRegionalError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        if (active) setRegionalChecking(false);
      });
    return () => { active = false; };
  }, [regionalEligible, regionalVersionKey, regionalYearsKey, regionalYears.length, regionalRetry, regionalTaskId, activeVersionId, isScenario]);

  async function editScenario(query = "", row?: ScenarioChange) {
    if (!task || !activeVersionId || editing || regionalSubmitting) return;
    autoDismissed.current = regionalVersionKey;
    setRegionalCountdown(null);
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

  const launchRegional = async () => {
    if (!task || !activeVersion?.id || !regionalCanStart)
      return;
    const years = [...regionalYears].sort((a, b) => a - b);
    const key = `${regionalVersionKey}:${years.join(",")}`;
    if (regionalLaunchKey.current === key) return;
    regionalLaunchKey.current = key;
    setRegionalCountdown(null);
    setRegionalError("");
    setRegionalSubmitting(true);
    try {
      const job = await startRegionalBatch({
        paper_task_id: task.id,
        version_id: activeVersion.id,
        years,
        acknowledge_uniform: !!requiresConsent && approvedCheck === currentRegionalCheck,
        samples: 2000,
      });
      const query = new URLSearchParams({
        analysis: job.paper,
        year: String(years[0]),
        job: job.id,
        years: years.join(","),
      });
      window.location.assign("?" + query.toString());
    } catch (e: unknown) {
      regionalLaunchKey.current = "";
      setRegionalError(e instanceof Error ? e.message : String(e));
      setRegionalSubmitting(false);
    }
  };
  const launchRegionalRef = useRef(launchRegional);
  launchRegionalRef.current = launchRegional;
  useEffect(() => {
    if (regionalCountdown === null) return;
    if (regionalCountdown === 0) {
      void launchRegionalRef.current();
      return;
    }
    const timer = window.setTimeout(
      () => setRegionalCountdown((value) => value === null ? null : Math.max(0, value - 1)),
      1000,
    );
    return () => window.clearTimeout(timer);
  }, [regionalCountdown]);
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
    setSupplements([]);
    attach(undefined);
    show("Cases");
    describe("");
    dialog(undefined);
    warn("");
    wait(false);
    setRegionalYears([2024]);
    setRegionalCheck(undefined);
    setRegionalCountdown(null);
    setRegionalError("");
    autoDismissed.current = "";
    regionalLaunchKey.current = "";
    setRegionalSubmitting(false);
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
            <button className="paper-brand" onClick={onBack}>← Project</button>
            <span className="paper-page-title">Paper analysis</span>
            {task && (
              <button
                className="paper-topbar-action"
                disabled={
                  (task.remote && (!regionalCanStart || !latest(task)?.validation?.calculated)) || !task.versions.length || !!task.proposal || task.status === "running" || !!task.question
                }
                onClick={() => task.remote ? void launchRegional() : openScenarios(true)}
              >
                {regionalSubmitting ? "正在创建计算任务…" : scenario ? "确认并重新计算 LCOP →" : "Compare all regions and years →"}
              </button>
            )}
          </div>
          <div className="paper-actions paper-toolbar-links">
            <a className="paper-link" href="?regional=D09" target="_blank" rel="noreferrer">论文情景试算 ↗</a>
            <a className="paper-link" href="?analysis=D04" target="_blank" rel="noreferrer">论文全地区分析 ↗</a>
            <a className="paper-link" href="?batch=D01" target="_blank" rel="noreferrer">D01 区域成本分析 ↗</a>
            <button className="paper-link" onClick={() => collapse(!collapsed)}>
              {collapsed ? "Show sidebar" : "Hide sidebar"}
            </button>
          </div>
          {task && (
            <div className="paper-actions paper-task-actions">
              <small>{editing ? "情景尚未保存" : task.remote ? "Saved on server" : stored ? "Saved locally" : "Unsaved"}</small>
              <button className="btn-secondary" onClick={() => dialog("Save method")}>
                Save as…
              </button>
              <button
                className="btn-secondary"
                disabled={
                  !!editing || (task.remote && !latest(task)?.validation?.calculated) || !task.versions.length || !!task.proposal || task.status === "running" || !!task.question
                }
                onClick={() => {
                  if (task.remote) {
                    const link = document.createElement("a");
                    link.href = base + "/paper-projects/" + task.id + "/project.json";
                    link.download = "project.json";
                    link.click();
                  } else download("draft.json", pretty(latest(task).project));
                }}
              >
                {task.remote ? "Export verified project.json" : "Export draft"}
              </button>
              <button
                className="btn-secondary"
                disabled={
                  !!editing || (task.remote && !latest(task)?.validation?.calculated) || !task.versions.length || !!task.proposal || task.status === "running" || !!task.question
                }
                onClick={() => dialog("Add to project")}
              >
                Add to project
              </button>
            </div>
          )}
        </div>
      </header>
      {regionalEligible && (
        <section className="card paper-regional-setup" aria-label="论文全地区分析设置">
          <div className="paper-row paper-regional-heading">
            <div>
              <h2>论文全地区分析{scenario && " · " + scenario.name}</h2>
              <p>{scenario ? "情景版本已保存。请核对年份与报价，点击顶部「确认并重新计算 LCOP」手动启动。" : "选择经济情景年份。每个所选年份将计算全部可用地区。"}</p>
            </div>
            {regionalChecking && (
              <small className="paper-checking-indicator" role="status">
                <span className="paper-loading-ring" aria-hidden="true" />
                正在检查所选年份的计算条件…
              </small>
            )}
          </div>
          <fieldset className="paper-regional-years" disabled={regionalSubmitting}>
            <legend>分析年份</legend>
            {REGIONAL_YEARS.map((year) => (
              <label key={year}>
                <input
                  type="checkbox"
                  checked={regionalYears.includes(year)}
                  onChange={(e) => {
                    setRegionalYears((current) => e.target.checked
                      ? [...current, year].sort((a, b) => a - b)
                      : current.filter((value) => value !== year));
                  }}
                />
                {year}
              </label>
            ))}
          </fieldset>
          {currentRegionalCheck && (
            <>
              <p
                className={currentRegionalCheck.ready ? "paper-regional-summary" : "paper-regional-error"}
                role={currentRegionalCheck.ready ? "status" : "alert"}
              >
                {currentRegionalCheck.ready
                  ? `${regionalYearsKey.split(",").map((year) => `${year} 年 ${currentRegionalCheck.region_counts[year] ?? 0} 个地区`).join(" · ")} · 前置检查通过`
                  : "前置检查未通过。请先查看检查错误和经济参数映射。"}
              </p>
              {activeVersion && <RegionalDiagnostics
                check={currentRegionalCheck}
                version={activeVersion}
                approved={approvedCheck === currentRegionalCheck}
                approve={v => approveCheck(v ? currentRegionalCheck : undefined)}
                disabled={regionalSubmitting}
                edit={row => void editScenario("", row)}
              />}
              {currentRegionalCheck.profile?.notes?.filter((note) => note.includes("基年")).map((note) => (
                <p key={note}>{note}</p>
              ))}
              {currentRegionalCheck.economic_mapping && (
                <section className="paper-regional-mapping" aria-label="经济商品映射检查">
                  <p>
                    经济参数商品匹配 {currentRegionalCheck.economic_mapping.mapped}/
                    {currentRegionalCheck.economic_mapping.total} 项
                    {!!currentRegionalCheck.economic_mapping.fixed && ` · ${currentRegionalCheck.economic_mapping.fixed} 项使用固定价`}
                    {currentRegionalCheck.economic_mapping.paper_fallback > 0 &&
                      ` · ${currentRegionalCheck.economic_mapping.paper_fallback} 项沿用论文价格迁移`}
                    {currentRegionalCheck.economic_mapping.paper_migration > 0 &&
                      ` · ${currentRegionalCheck.economic_mapping.paper_migration} 项年度费用按论文基准迁移`}
                    {currentRegionalCheck.economic_mapping.api_suggested > 0 &&
                      ` · ${currentRegionalCheck.economic_mapping.api_suggested} 项为 API 映射建议`}
                  </p>
                  <p>
                    已匹配商品的兼容报价可用率
                    {currentRegionalCheck.economic_mapping.quote_coverage === null
                      ? "暂无可核对的已匹配商品报价"
                      : `${Math.round(currentRegionalCheck.economic_mapping.quote_coverage * 100)}%（${currentRegionalCheck.economic_mapping.quote_available}/${currentRegionalCheck.economic_mapping.quote_total} 项参数-地区-年份组合）`}
                  </p>
                  <p>
                    可采用地区报价的经济项中，报价覆盖占比
                    {currentRegionalCheck.economic_mapping.modeled_quote_coverage === null
                      ? "暂无可核对的模型经济项"
                      : `${Math.round(currentRegionalCheck.economic_mapping.modeled_quote_coverage * 100)}%（${currentRegionalCheck.economic_mapping.modeled_quote_available}/${currentRegionalCheck.economic_mapping.modeled_quote_total} 项参数-地区-年份组合）`}
                  </p>
                  {currentRegionalCheck.economic_mapping.paper_fallback > 0 && (
                    <>
                      <p className="paper-regional-error">
                        沿用论文价格的参数不会体现地区价格差异。请检查映射明细，再手动启动计算。
                      </p>
                      <p>存在未映射参数时不会自动启动全地区计算。</p>
                    </>
                  )}
                  {currentRegionalCheck.economic_mapping.paper_migration > 0 && (
                    <>
                      <p className="paper-regional-error">
                        年度费用未使用对应的地区商品报价，而是按论文成本基准迁移。请检查明细后再启动计算。
                      </p>
                      <p>存在按论文基准迁移的年度费用时不会自动启动全地区计算。</p>
                    </>
                  )}
                  {currentRegionalCheck.economic_mapping.quote_missing > 0 && (
                    <>
                      <p className="paper-regional-error">
                        部分已匹配商品在所选地区或年份没有单位兼容的报价，这些组合运行时会回退到论文迁移价格。
                      </p>
                      <p>报价覆盖不完整时不会自动启动全地区计算。</p>
                    </>
                  )}
                  {currentRegionalCheck.economic_mapping.api_suggested > 0 && (
                    <>
                      <p className="paper-regional-error">
                        API 映射为建议结果。请查看明细；点击手动启动表示确认采用本次映射。
                      </p>
                      <p>存在待审阅的 API 映射时不会自动启动全地区计算。</p>
                    </>
                  )}
                  <details>
                    <summary>查看路线级经济参数映射</summary>
                    <div className="paper-regional-mapping-list">
                      {currentRegionalCheck.economic_mapping.items.map((item) => (
                        <p key={item.route + "/" + item.key}>
                          <strong>{item.route} · {item.key}</strong>
                          {" · "}
                          {item.status === "fixed" ? "固定价格" : item.status === "mapped"
                            ? `匹配 ${item.commodity}（${item.method}）`
                            : item.status === "api_suggested"
                              ? `API 建议匹配 ${item.commodity}（${item.method}）`
                              : item.status === "paper_migration"
                                ? `年度费用按论文基准迁移（${item.method}）`
                                : "保留论文价格迁移"}
                          {" · "}
                          {item.reason}
                          {Object.entries(item.distinct_by_year ?? {}).map(([year, count]) =>
                            <small key={year}> · {year} 年 {count} 种有效报价</small>)}
                          {item.quote_total > 0 && (
                            <small>
                              {" · 报价覆盖 "}{item.quote_available}/{item.quote_total}
                              {item.quote_missing_regions.length > 0 &&
                                ` · 缺价 ${item.quote_missing_regions.slice(0, 4).join("、")}${item.quote_missing_regions.length > 4 ? " 等" : ""}`}
                            </small>
                          )}
                        </p>
                      ))}
                    </div>
                  </details>
                </section>
              )}
            </>
          )}
          {currentRegionalCheck?.errors.map((item) => (
            <p className="paper-regional-error" role="alert" key={item}>{item}</p>
          ))}
          {regionalError && <p className="paper-regional-error" role="alert">{regionalError}</p>}
          {regionalError && (
            <button className="btn-secondary" disabled={regionalChecking} onClick={() => setRegionalRetry((n) => n + 1)}>
              Retry checks
            </button>
          )}
          {regionalYears.length === 0 && (
            <p className="paper-regional-error" role="alert">至少选择一个年份。</p>
          )}
          {regionalCountdown !== null && (
            <div className="paper-countdown" role="status">
              <div className="paper-countdown-copy">
                <strong>前置检查已通过</strong>
                <span>将在 {regionalCountdown} 秒后自动开始全地区 LCOP 计算</span>
                <div className="paper-countdown-track" aria-hidden="true">
                  <span style={{ width: ((30 - regionalCountdown) / 30 * 100) + "%" }} />
                </div>
              </div>
              <button className="btn-secondary" disabled={!regionalCanStart} onClick={() => void launchRegional()}>
                立即开始计算
              </button>
              <button
                className="paper-link"
                onClick={() => {
                  autoDismissed.current = regionalVersionKey;
                  try {
                    sessionStorage.setItem(dismissedRegionalKey(regionalVersionKey), "1");
                  } catch {
                    // Keep the cancellation in memory if session storage is unavailable.
                  }
                  setRegionalCountdown(null);
                }}
              >
                取消自动开始
              </button>
            </div>
          )}
          {!scenario && autoDismissed.current === regionalVersionKey && regionalCountdown === null && (
            <p role="status">已取消自动启动。你可以继续审核结果，需要计算时点击顶部的 Compare all regions and years。</p>
          )}
          {regionalSubmitting && <p role="status">正在创建全地区分析任务…</p>}
        </section>
      )}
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
        {!collapsed && (
          <aside className="card paper-side">
            <button className="btn-primary" onClick={() => switchTask()}>
              ＋ New extraction
            </button>
            {task && (
              <>
                <h3>Source file</h3>
                <button className="paper-item" onClick={() => show("Source")}>
                  {task.file}
                </button>
                {task.files?.slice(1).map((f) => (
                  <a key={f.id} href={docRoot + f.id} target="_blank" rel="noreferrer">
                    {f.name} ↗
                  </a>
                ))}
                <h3>Template</h3>
                <button className="paper-item" onClick={() => show("Template")}>
                  {task.method.name}
                </button>
              </>
            )}
            <h3>History</h3>
            <div className="paper-history">
              {!tasks.length && <p>Your saved drafts will appear here.</p>}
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
                    title="Delete draft"
                    aria-label={"Delete draft " + t.file}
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
        )}
        {!task ? (
          <section className="card paper-start">
            <div>
              <div className="paper-flow-steps" aria-label="Analysis workflow">
                <span className="active">1 · Upload paper</span>
                <span>2 · Extract and complete routes</span>
                <span>3 · Verify and export project.json</span>
              </div>
              <h2>Build a runnable OpenPyTEA project from a paper</h2>
              {backend && !backend.codex && (
                <p role="alert">Codex was not found. Check CODEX_BIN in the backend environment.</p>
              )}
              <p>
                {backend?.codex
                  ? "Codex identifies complete technology routes, builds the OpenPyTEA project, fills missing inputs with documented assumptions, then runs OpenPyTEA for every route."
                  : "Local preview · Explore BREX or open a file for manual review."}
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
                <strong>{source?.name || "Drop your paper here"}</strong>
                <small>
                  {!source
                    ? "PDF or Markdown · Up to 100 MB"
                    : source.url === sampleUrl
                      ? "Saved BREX extraction · 3 route families"
                      : live
                        ? "Codex · Document analysis"
                        : "Local file · No model call"}
                </small>
                <div className="paper-actions">
                  <button
                    className="btn-secondary"
                    disabled={busy}
                    onClick={() => picker.current?.click()}
                  >
                    {source ? "Change file" : "Choose file"}
                  </button>
                  {source?.url !== sampleUrl && (
                    <button
                      className="paper-link"
                      disabled={busy}
                      onClick={() => {
                        warn("");
                        attach(example);
                      }}
                    >
                      View offline BREX example →
                    </button>
                  )}
                </div>
              </div>
              {source?.url !== sampleUrl && (
                <details className="paper-advanced">
                  <summary>Advanced extraction options</summary>
                  {live && (
                    <label>
                      Supplementary files (optional){" "}
                      <input
                        type="file"
                        multiple
                        accept=".pdf,.md,.markdown,.txt,.csv"
                        disabled={busy}
                        onChange={(e) => setSupplements(Array.from(e.target.files ?? []))}
                      />
                    </label>
                  )}
                  <label htmlFor="paper-mode">Extraction mode</label>
                  <select
                    id="paper-mode"
                    disabled={busy}
                    value={mode}
                    onChange={(e) => setMode(e.target.value)}
                  >
                    <option value="auto">Codex · Autonomous extraction</option>
                    <option value="cooperative">Codex · Ask about important decisions</option>
                    <option value="manual">Manual draft · Offline</option>
                    <option value="strict">Codex · Paper values and conversions only</option>
                  </select>
                  <div className="paper-row">
                    <label htmlFor="paper-method">Extraction template</label>
                    <div className="paper-actions">
                      <button className="paper-link" onClick={() => dialog("Prompt")}>View prompt</button>
                      <button className="paper-link" onClick={() => dialog("JSON template")}>View JSON template</button>
                    </div>
                  </div>
                  <select
                    id="paper-method"
                    value={method.id}
                    disabled={busy}
                    onChange={(e) => choose(methods.find((m) => m.id === e.target.value) ?? backend?.template ?? platform)}
                  >
                    <option value="default">OpenPyTEA default</option>
                    {methods.map((m) => <option key={m.id} value={m.id}>{m.kind} · {m.name}</option>)}
                  </select>
                  <label htmlFor="paper-notes">Additional instructions <small>(optional)</small></label>
                  <textarea
                    id="paper-notes"
                    rows={3}
                    disabled={busy}
                    placeholder="For example, preserve only complete routes reported in the paper."
                    value={instructions}
                    onChange={(e) => describe(e.target.value)}
                  />
                </details>
              )}
              <div className="paper-row">
                <p>
                  {live
                    ? "Codex can run commands, read and write files, and use web search under your local settings. Paper content and instructions go to your configured provider. Use trusted inputs only."
                    : "Local preview · No model calls."}
                </p>
                <button className="btn-primary" disabled={!source || busy || (automated && !live)} onClick={start}>
                  {busy
                    ? "正在准备分析…"
                    : source?.url === sampleUrl
                      ? "打开示例分析"
                      : mode === "manual"
                        ? "创建手动草稿"
                        : "开始论文分析"}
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
              editScenario={regionalEligible && !regionalSubmitting ? editScenario : undefined}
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
                <span className="paper-loading-ring" /> 正在解析情景要求…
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
              editScenario={regionalEligible && !regionalSubmitting ? row => void editScenario("", row) : undefined}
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
