import { ScenarioSummary } from "./ScenarioEditor";
import { scenarioField, type ScenarioChange } from "./scenario";
import { useState } from "react";
import { useLocale, tr } from "../i18n";
import {
  fields,
  getValue,
  setValue,
  pretty,
  parseProject,
  latest,
  differences,
  schema,
  download,
  missing,
  routeFor,
} from "./model";
import type { Evidence, Task, Version, Project, Field } from "./model";
import report from "./data/missing_inputs.md?raw";

interface Props {
  editScenario?: (row?: ScenarioChange) => void;
  task: Task;
  panel: string;
  show: (panel: string) => void;
  propose: (v: Version) => void;
  decide: (accept: boolean) => void;
  source?: { name: string; url: string; markdown?: string };
  reattach: () => void;
}
function EvidenceList({ version, go }: { version?: Version; go: (page: number) => void }) {
  const conversions = version?.validation?.economics?.conversion_audit ?? [];
  const conversionApi = version?.validation?.economics?.conversion_api;
  return (
    <div className="paper-stack">
      {conversions.length > 0 && (
        <>
          <div className="paper-row">
            <strong>{conversionApi?.provider === "pint" ? "Local unit conversions" : "API unit conversions"}</strong>
            <span>{conversionApi?.provider === "pint" ? "Pint" : conversionApi?.model ?? conversionApi?.provider ?? "Responses API"}</span>
          </div>
          {conversions.map((row) => (
            <div className="paper-case" key={row.route + "/" + row.key}>
              <strong>{row.route} · {row.key}</strong>
              <p>
                Consumption {row.consumption.toLocaleString(undefined, { maximumSignificantDigits: 8 })} {row.consumption_unit}/operating day
                · Price {row.price.toLocaleString(undefined, { maximumSignificantDigits: 8 })} {row.price_unit}
              </p>
              <p>{row.formula}</p>
              {row.price_override && <p>Price override applied after unit conversion.</p>}
              <div className="paper-actions">
                <span>{row.basis}</span>
                <span className="paper-tag">Backend check passed</span>
              </div>
            </div>
          ))}
        </>
      )}
      {version && (
        <>
          <div className="paper-row">
            <strong>Parameter sources</strong>
            <button
              className="paper-link"
              onClick={() => download("provenance.json", pretty(version.provenance ?? []))}
            >
              Download evidence
            </button>
          </div>
          {version.provenance?.map((row: Evidence, j) => (
            <div key={j} className="paper-case">
              <strong>
                {row.path} · {pretty(row.value)}
              </strong>
              <div className="paper-actions">
                <span className={row.type === "external" ? "paper-warn" : ""}>{row.type}</span>
                {Number.isInteger(row.page) && (
                  <button className="paper-link" onClick={() => go(row.page!)}>
                    p. {row.page} ↗
                  </button>
                )}
                {row.url?.startsWith("https://doi.org/") && (
                  <a href={row.url} target="_blank" rel="noreferrer">
                    {row.url} ↗
                  </a>
                )}
              </div>
              {row.quote && <p>“{row.quote}”</p>}
              {row.basis && <p>{row.basis}</p>}
            </div>
          ))}
        </>
      )}
    </div>
  );
}
const tabs = ["Cases", "Parameters", "JSON", "Template", "Missing inputs", "Source", "Changes"];
const taskStatusLabel: Record<string, string> = {
  running: "分析中",
  waiting: "待补充",
  completed: "已完成",
  failed: "失败",
  cancelled: "已取消",
};
export default function Results({ editScenario, task, panel, show, propose, decide, source, reattach }: Props) {
  const { locale } = useLocale();
  const l = (zh: string, en: string) => tr(locale, zh, en);
  const panelLabel = (key: string) => ({
    Cases: l("案例", "Cases"), Template: l("模板", "Template"), Source: l("原文", "Source"),
    Evidence: l("证据", "Evidence"), Parameters: l("参数", "Parameters"),
    JSON: "JSON", "Missing inputs": l("缺失输入", "Missing inputs"), Changes: l("变更", "Changes"),
  }[key] ?? key);
  const progressLabel = (value: string) => {
    if (locale === "en") return value.replace(/Codex/gi, "Tea Audit Agent").replace(/OpenPyTEA/gi, "Tea Audit Agent");
    const known: Record<string, string> = {
      "Codex is building the project from paper evidence…": "正在根据论文证据构建项目…",
      "Codex is building the project from paper evidence...": "正在根据论文证据构建项目…",
      "Reading uploaded documents…": "正在读取上传的文档…",
      "Running OpenPyTEA for all routes…": "正在校验所有技术路线…",
      "Running OpenPyTEA for all routes...": "正在校验所有技术路线…",
      "More information needed": "需要补充更多信息",
      "Analysis cancelled": "分析已取消",
    };
    if (known[value]) return known[value];
    return value.replace(/Codex is building the project from paper evidence…?/gi, "正在根据论文证据构建项目…")
      .replace(/Codex is repairing the project\s*·\s*(\d+\/\d+)/gi, "正在修复项目（第 $1 次）")
      .replace(/Extracting paper evidence with Responses API\s*·\s*(\d+\/\d+)/gi, "正在提取论文证据（第 $1 次）")
      .replace(/Running OpenPyTEA for all routes…?/gi, "正在校验所有技术路线…")
      .replace(/Reading uploaded documents…?/gi, "正在读取上传的文档…")
      .replace(/Converting inputs locally with Pint and verifying OpenPyTEA…?/gi, "正在本地换算输入并校验计算结果…")
      .replace(/Detected (\d+) economic discrepancies/gi, "发现 $1 项经济参数差异")
      .replace(/Codex/gi, "Tea Audit Agent").replace(/OpenPyTEA/gi, "Tea Audit Agent");
  };
  const [index, select] = useState(0);
  const [page, setPage] = useState(task.demo ? 14 : 1);
  const [raw, write] = useState<string>();
  const [error, warn] = useState("");
  const [field, edit] = useState<Field>();
  const [value, set] = useState("");
  const [compare, choose] = useState<number>();
  const [json, toggle] = useState(false);
  const version = task.proposal ?? latest(task);
  const locked = !!task.proposal || task.status === "running" || !!task.question;
  if (!version) {
    const progressText = progressLabel(task.progress || l("正在连接分析任务…", "Connecting to analysis…"));
    const stageNames = ["读取论文", "提取证据", "构建路线与参数", "运行 Tea Audit Agent 校验"];
    const progressLower = progressText.toLowerCase();
    const stage = progressLower.includes("reading") || progressLower.includes("document")
      ? 0
      : progressLower.includes("evidence") || progressLower.includes("responses api")
        ? 1
        : progressLower.includes("Tea Audit Agent") || progressLower.includes("verifying") || progressLower.includes("discrepanc")
          ? 3
          : 2;
    const stopped = task.status === "failed" || task.status === "cancelled";
    return (
      <section className="card paper-results">
        <div className="paper-row paper-head">
          <h2>{l("论文提取结果", "Extraction results")}</h2>
          <span className={"paper-tag " + (task.status === "failed" || task.status === "cancelled" ? "paper-tag-warn" : "")}>
            {taskStatusLabel[task.status || ""] || "草稿"}
          </span>
        </div>
        <div className="paper-tabs">
          {["Cases", "Template", "Source", "Evidence"].map((t) => (
            <button key={t} className={panel === t ? "chosen" : ""} onClick={() => show(t)}>
              {panelLabel(t)}
            </button>
          ))}
        </div>
        <div className="paper-scroll">
          {panel === "Template" ? (
            <pre>{task.method.text}</pre>
          ) : panel === "Source" ? (
            <iframe src={source?.url} title={l("论文原文", "Paper")} />
          ) : panel === "Evidence" ? (
            <p>{l("提取出参数后，这里会显示对应证据。", "Evidence will appear with the extracted parameters.")}</p>
          ) : (
            <>
              <div className={"paper-analysis-progress " + (stopped ? "is-stopped" : "")} role="status" aria-live="polite">
                <div className="paper-progress-heading">
                  <span className={"paper-progress-mark " + (stopped ? "is-stopped" : "")} aria-hidden="true">
                    {stopped ? "!" : task.status === "waiting" ? "?" : "↻"}
                  </span>
                  <div>
                    <strong>{task.status === "waiting" ? "需要你补充信息" : stopped ? (task.status === "failed" ? "分析遇到问题" : "分析已取消") : "正在分析论文"}</strong>
                    <p>{progressText}</p>
                  </div>
                </div>
                {!stopped && task.status !== "waiting" && (
                  <ol className="paper-progress-steps">
                    {stageNames.map((name, index) => (
                      <li key={name} className={index < stage ? "is-done" : index === stage ? "is-active" : ""}>
                        <span aria-hidden="true">{index < stage ? "✓" : String(index + 1).padStart(2, "0")}</span>
                        {name}
                      </li>
                    ))}
                  </ol>
                )}
              </div>
              <p>
                {task.question
                  ? l("请在左侧对话中回答问题，分析将从此处继续。", "Answer the question in the conversation on the left to continue.")
                  : stopped
                    ? l("可以在左侧查看运行记录，修正输入后重试。", "Review the run log on the left, correct the inputs, and retry.")
                    : l("路线、缺失参数和 project.json 将在分析完成后显示。", "Routes, missing inputs, and project.json will appear when analysis is complete.")}
              </p>
              {task.status === "running" && <div className="paper-progress-track" aria-hidden="true"><span /></div>}
            </>
          )}
        </div>
      </section>
    );
  }
  const saved = latest(task)?.project ?? version.project;
  const project = task.proposal?.project ?? saved;
  const { plants } = project;
  const i = Math.min(index, plants.length - 1);
  const p = plants[i];
  const v = task.versions.length;
  const other = Math.min(compare ?? v - 2, v - 2);
  const before = task.proposal ? latest(task)?.project : task.versions[other]?.project;
  const changes = before ? differences(before, project) : [];
  const issueCount = plants.reduce((n, e) => n + missing(e).length, 0);
  function review(project: Project, title: string) {
    try {
      const parsed = parseProject(pretty(project));
      if (!differences(saved, parsed).length) throw Error("No changes to review.");
      propose({ project: parsed, title });
      write(undefined);
      edit(undefined);
      warn("");
      choose(undefined);
    } catch (e) {
      warn(String(e));
    }
  }
  function navigate(tab: string) {
    show(tab);
    edit(undefined);
    warn("");
  }
  function go(n: number) {
    setPage(n);
    navigate("Source");
  }
  function changeValue(f: Field) {
    const draft = structuredClone(saved);
    setValue(
      draft.plants[i],
      f.path,
      value.trim() === "" ? null : Number(value) / (f.fraction ? 100 : 1),
    );
    review(draft, "Edited " + f.label + " · Case " + (i + 1));
  }
  const url = (source?.url ?? "") + (source?.markdown === undefined ? "#page=" + page : "");
  return (
    <section className="card paper-results">
      <div className="paper-row paper-head">
        <h2>{l("论文提取结果", "Extraction results")}</h2>
        {editScenario && <button className="btn-primary" onClick={() => editScenario()}>情景修改</button>}
        <button className="paper-link" onClick={() => navigate("Changes")}>
          v{v} · {task.proposal ? "Review pending" : "Version history"} ▾
        </button>
      </div>
      <div className="paper-tabs">
        {(task.remote ? [...tabs, "Evidence"] : tabs).map((t) => (
          <button key={t} className={panel === t ? "chosen" : ""} onClick={() => navigate(t)}>
            {panelLabel(t)}
          </button>
        ))}
      </div>
      {task.proposal && (
        <div className="paper-row paper-review">
          <button className="paper-link" onClick={() => navigate("Changes")}>
            {v ? changes.length + " proposed changes" : "Review first draft"}
          </button>
          <div className="paper-actions">
            <button className="btn-secondary" onClick={() => decide(false)}>
              Reject
            </button>
            <button
              className="btn-primary"
              onClick={() => {
                write(undefined);
                edit(undefined);
                choose(undefined);
                decide(true);
              }}
            >
              Accept
            </button>
          </div>
        </div>
      )}
      <div key={panel} className="paper-scroll">
        {error && <p role="alert">{error}</p>}
        {panel === "Evidence" && <EvidenceList version={version} go={go} />}
        {panel === "Cases" && (
          <>
            <div className="paper-row">
              <strong>
                {plants.length} {task.demo && plants.every(routeFor) ? "route families" : "cases"}
              </strong>
              <button className="paper-link" onClick={() => navigate("Missing inputs")}>
                {issueCount} input gaps →
              </button>
            </div>
            {version.validation?.scenario && <details className="ps-version">
              <summary>{version.title} · 基于 v{task.versions.findIndex(item => item.id === version.validation?.scenario?.base) + 1} · 查看修改</summary>
              <p>{version.validation.scenario.basis}</p>
              {version.validation.scenario.overlap && <p>{version.validation.scenario.overlap === "split"
                ? "已调减原汇总费用" : "假设原汇总费用不包含新增投入"}</p>}
              {!!version.validation.scenario.credits.length && <p>已确认保留原政策收入</p>}
              <ScenarioSummary review={version.validation.scenario} version={version} />
            </details>}
            {task.remote && <p>{project.project.description}</p>}
            {plants.map((entry, j) => {
              const info = task.demo ? routeFor(entry) : undefined;
              const trial = version.validation?.base_trials?.[j];
              const parent = version.validation?.scenario &&
                task.versions.find(v => v.id === version.validation?.scenario?.base);
              const previousTrial = parent?.validation?.base_trials?.[j];
              return (
                <div className="paper-case" key={entry.name}>
                  <small>
                    CASE {String(j + 1).padStart(2, "0")} {info && " · " + info.count + " combinations"}
                  </small>
                  <strong>{info?.name || entry.name}</strong>
                  {previousTrial && trial && <p>
                    基准 LCOP {previousTrial.lcop.toLocaleString(undefined, { maximumSignificantDigits: 6 })}
                    {" → "}{trial.lcop.toLocaleString(undefined, { maximumSignificantDigits: 6 })} {trial.currency} / {trial.product}
                  </p>}
                  {version.estimated && <span className="paper-warn">{previousTrial ? "用户情景假设" : "Estimated inputs"}</span>}
                  {info && <p>{info.steps}</p>}
                  <div className="paper-row">
                    <span className={missing(entry).length ? "paper-warn" : ""}>
                      {previousTrial ? "Tea Audit Agent 基准计算完成" : trial ? `Verified · LCOP ${trial.lcop.toLocaleString(undefined, { maximumSignificantDigits: 6 })} ${trial.currency} / ${trial.product}`
                        : missing(entry).length ? "Incomplete" : "Ready to validate"}
                    </span>
                    <button
                      className="paper-link"
                      onClick={() => {
                        select(j);
                        navigate("Parameters");
                      }}
                    >
                      Review parameters →
                    </button>
                  </div>
                </div>
              );
            })}
            {task.demo && (
              <button className="paper-link" onClick={() => go(14)}>
                View study boundary · p. 14 ↗
              </button>
            )}
          </>
        )}
        {panel === "Parameters" && (
          <>
            <select
              aria-label="Case"
              value={i}
              onChange={(e) => {
                select(+e.target.value);
                edit(undefined);
                warn("");
              }}
            >
              {plants.map((r, j) => (
                <option key={r.name} value={j}>
                  {j + 1}. {(task.demo && routeFor(r)?.name) || r.name}
                </option>
              ))}
            </select>
            <p>
              {locked
                ? "Review the pending turn before editing."
                : "Click a value to edit it. Leave the input empty to mark it missing."}{" "}
              {editScenario ? "投入和经济参数会打开情景修改，其他参数仍使用原编辑流程。" : task.remote && "See Evidence for units. Edit additional fields in JSON."}
            </p>
            <table>
              <thead>
                <tr>
                  <th>Parameter</th>
                  <th>Value</th>
                  <th>Source</th>
                </tr>
              </thead>
              <tbody>
                {fields(p).map((f) => {
                  const n = getValue(p, f.path);
                  const original = task.versions[0]?.project.plants.find((a) => a.name === p.name);
                  const path = (f.path.startsWith("[") ? JSON.parse(f.path) : [f.path])
                    .map((k: string) => k.replaceAll("~", "~0").replaceAll("/", "~1"))
                    .join("/");
                  const row = version.provenance?.find(
                    (r) => r.path === "/plants/" + i + "/plant/" + path,
                  );
                  const derived = f.path === "plant_utilization" || f.path.includes("consumption");
                  const cited = task.demo && original && n !== null && getValue(original, f.path) === n;
                  return (
                    <tr key={f.path}>
                      <td>{f.label}</td>
                      <td>
                        {field?.path === f.path && !locked ? (
                          <form
                            className="paper-edit"
                            onSubmit={(e) => {
                              e.preventDefault();
                              changeValue(f);
                            }}
                          >
                            <input
                              autoFocus
                              type="number"
                              step="any"
                              aria-label={f.label}
                              value={value}
                              onChange={(e) => set(e.target.value)}
                            />
                            <button className="paper-link">Review</button>
                            <button type="button" className="paper-link" onClick={() => edit(undefined)}>
                              Cancel
                            </button>
                          </form>
                        ) : (
                          <button
                            disabled={locked}
                            className="paper-link"
                            aria-label={"Edit " + f.label}
                            onClick={() => {
                              const row = editScenario && scenarioField(version, i, f.path);
                              if (row && editScenario) return editScenario(row);
                              edit(f);
                              set(n === null ? "" : String(n * (f.fraction ? 100 : 1)));
                              warn("");
                            }}
                          >
                            {n === null
                              ? "Add value"
                              : (n * (f.fraction ? 100 : 1)).toLocaleString("en-US", {
                                  maximumFractionDigits: 5,
                                }) +
                                (f.fraction
                                  ? "%"
                                  : f.unit && (!task.remote || f.unit === "yr")
                                    ? " " + f.unit
                                    : "")}
                          </button>
                        )}
                      </td>
                      <td>
                        {n === null ? (
                          <span className="paper-warn">Missing</span>
                        ) : task.remote ? (
                          <button
                            className="paper-link"
                            title={row?.basis}
                            onClick={() => navigate("Evidence")}
                          >
                            {row?.type ?? "Unverified"}
                            {row?.page ? " · " + row.page : ""}
                          </button>
                        ) : cited ? (
                          <button className="paper-link" onClick={() => go(19)}>
                            {derived ? "Calc." : "PDF"} · 19
                          </button>
                        ) : (
                          "Edited"
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {task.demo && (
              <div className="paper-evidence">
                <strong>Source evidence · Page 19</strong>
                <p>“Annual operating time is set at 7,200 hours.”</p>
                <p>
                  At full load, 7,200 ÷ 8,760 = 82.19%. The reference 10 kt/year corresponds to 33,333.33
                  kg per operating day.
                </p>
                <button className="paper-link" onClick={() => go(19)}>
                  View source ↗
                </button>
              </div>
            )}
          </>
        )}
        {panel === "JSON" && (
          <div className="paper-stack">
            <div className="paper-row">
              <strong>project.json</strong>
              <button
                className="btn-secondary"
                disabled={locked || raw === undefined}
                onClick={() => {
                  write(undefined);
                  warn("");
                }}
              >
                Reset editor
              </button>
            </div>
            <textarea
              rows={20}
              spellCheck={false}
              className="paper-code"
              aria-label="Project JSON"
              readOnly={locked}
              value={task.proposal ? pretty(project) : (raw ?? pretty(project))}
              onChange={(e) => write(e.target.value)}
            />
            <button
              className="btn-primary"
              disabled={locked || raw === undefined}
              onClick={() => {
                try {
                  review(parseProject(raw!), "Edited project.json");
                } catch (e) {
                  warn(String(e));
                }
              }}
            >
              Review JSON changes
            </button>
          </div>
        )}
        {panel === "Template" && (
          <>
            <div className="paper-row">
              <strong>{task.method.name}</strong>
              <div className="seg-toggle">
                <button className={!json ? "active" : ""} onClick={() => toggle(false)}>
                  Prompt
                </button>
                <button className={json ? "active" : ""} onClick={() => toggle(true)}>
                  JSON
                </button>
              </div>
            </div>
            {task.instructions && <p>{task.instructions}</p>}
            <pre>{json ? schema : task.method.text}</pre>
          </>
        )}
        {panel === "Missing inputs" && (
          <>
            {version.estimated && (
              <div className="paper-evidence" role="status">
                <strong>
                  Engineering estimates ·{" "}
                  {version.validation?.calculated ? "Tea Audit Agent trial passed" : "review before use"}
                </strong>
                <p>
                  Estimated values are assumptions, not values reported by the paper. Check the report
                  and evidence for each assumption.
                </p>
                {version.validation?.base_trials && <pre>{pretty(version.validation.base_trials)}</pre>}
              </div>
            )}
            {task.remote && (
              <div className="paper-stack">
                <strong>{version.validation?.calculated ? "All routes passed Tea Audit Agent" : "Calculation requires validation"}</strong>
                <div className="paper-actions">
                  <button
                    className="paper-link"
                    onClick={() => download("missing_inputs.md", version.report ?? "")}
                  >
                    Download report
                  </button>
                  <button
                    className="paper-link"
                    onClick={() => download("validation.json", pretty(version.validation))}
                  >
                    Download checks
                  </button>
                </div>
                <details open>
                  <summary>Extraction report</summary>
                  <pre>{version.report}</pre>
                </details>
              </div>
            )}
            <h3>Current input gaps</h3>
            {plants.map((e, j) => (
              <div key={e.name} className="paper-case">
                <strong>{e.name}</strong>
                <p>{missing(e).join(" · ") || (version.validation?.calculated ? "Verified" : "Ready for validation")}</p>
                <button
                  className="paper-link"
                  onClick={() => {
                    select(j);
                    navigate("Parameters");
                  }}
                >
                  Edit parameters →
                </button>
              </div>
            ))}
            {task.demo && (
              <>
                <button className="btn-secondary" onClick={() => download("missing_inputs.md", report)}>
                  Download original report
                </button>
                <details>
                  <summary>Original BREX report · v1</summary>
                  <pre>{report}</pre>
                </details>
              </>
            )}
          </>
        )}
        {panel === "Source" &&
          (source ? (
            <>
              <div className="paper-row">
                <strong>{source.name}</strong>
                <a href={url} target="_blank" rel="noreferrer">
                  Open file ↗
                </a>
              </div>
              {task.demo && (
                <div className="paper-chips">
                  {[14, 19, 20].map((n) => (
                    <button key={n} onClick={() => setPage(n)}>
                      Page {n}
                    </button>
                  ))}
                </div>
              )}
              {source.markdown !== undefined ? (
                <pre>{source.markdown}</pre>
              ) : (
                <iframe key={url} src={url} title="Paper PDF" />
              )}
            </>
          ) : (
            <>
              <p>
                Reattach {task.file} to view its contents. Local files are released when you leave the
                workspace.
              </p>
              <button className="btn-secondary" onClick={reattach}>
                Reattach file
              </button>
            </>
          ))}
        {panel === "Changes" && (
          <>
            {task.proposal ? (
              <h3>{task.proposal.title}</h3>
            ) : (
              <>
                <h3>
                  Version {v} · {latest(task).title}
                </h3>
                {v > 1 ? (
                  <div className="paper-row">
                    <select
                      aria-label="Compare with"
                      value={other}
                      onChange={(e) => choose(+e.target.value)}
                    >
                      {task.versions.slice(0, -1).map((s, j) => (
                        <option key={j} value={j}>
                          v{j + 1} · {s.title}
                        </option>
                      ))}
                    </select>
                    <button
                      className="btn-secondary"
                      disabled={locked || !changes.length}
                      onClick={() =>
                        task.remote
                          ? propose(task.versions[other])
                          : review(task.versions[other].project, "Restore v" + (other + 1))
                      }
                    >
                      Restore v{other + 1}
                    </button>
                  </div>
                ) : (
                  <p>Changes will appear here after your first revision.</p>
                )}
              </>
            )}
            {before && (
              <>
                <p>
                  {task.proposal ? "Current → proposed" : "v" + (other + 1) + " → v" + v} ·{" "}
                  {changes.length} changes
                </p>
                {changes.map((c) => (
                  <div key={c.path} className="paper-case">
                    <strong>{c.path}</strong>
                    <div className="paper-diff">
                      <del>{c.before}</del> → <ins>{c.after}</ins>
                    </div>
                  </div>
                ))}
              </>
            )}
          </>
        )}
      </div>
    </section>
  );
}
