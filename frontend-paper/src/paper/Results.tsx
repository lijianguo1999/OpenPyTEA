import { useState } from "react";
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
export default function Results({ task, panel, show, propose, decide, source, reattach }: Props) {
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
    return (
      <section className="card paper-results">
        <div className="paper-row paper-head">
          <h2>Extraction results</h2>
          <span className="paper-tag">{task.status}</span>
        </div>
        <div className="paper-tabs">
          {["Cases", "Template", "Source", "Evidence"].map((t) => (
            <button key={t} className={panel === t ? "chosen" : ""} onClick={() => show(t)}>
              {t}
            </button>
          ))}
        </div>
        <div className="paper-scroll">
          {panel === "Template" ? (
            <pre>{task.method.text}</pre>
          ) : panel === "Source" ? (
            <iframe src={source?.url} title="Paper" />
          ) : panel === "Evidence" ? (
            <p>Evidence will appear with the extracted parameters.</p>
          ) : (
            <>
              <h3>{task.progress}</h3>
              <p>
                {task.question
                  ? "Reply in the conversation to continue."
                  : "Cases, missing inputs and project.json will appear here when a draft is available."}
              </p>
              <p>Evidence will appear with the extracted parameters.</p>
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
        <h2>Extraction results</h2>
        <button className="paper-link" onClick={() => navigate("Changes")}>
          v{v} · {task.proposal ? "Review pending" : "Version history"} ▾
        </button>
      </div>
      <div className="paper-tabs">
        {(task.remote ? [...tabs, "Evidence"] : tabs).map((t) => (
          <button key={t} className={panel === t ? "chosen" : ""} onClick={() => navigate(t)}>
            {t}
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
            {task.remote && <p>{project.project.description}</p>}
            {plants.map((entry, j) => {
              const info = task.demo ? routeFor(entry) : undefined;
              const trial = version.validation?.base_trials?.[j];
              return (
                <div className="paper-case" key={entry.name}>
                  <small>
                    CASE {String(j + 1).padStart(2, "0")} {info && " · " + info.count + " combinations"}
                  </small>
                  <strong>{info?.name || entry.name}</strong>
                  {version.estimated && <span className="paper-warn">Estimated inputs</span>}
                  {info && <p>{info.steps}</p>}
                  <div className="paper-row">
                    <span className={missing(entry).length ? "paper-warn" : ""}>
                      {trial ? `Verified · LCOP ${trial.lcop.toLocaleString(undefined, { maximumSignificantDigits: 6 })} ${trial.currency} / ${trial.product}`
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
              {task.remote && "See Evidence for units. Edit additional fields in JSON."}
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
                  {version.validation?.calculated ? "OpenPyTEA trial passed" : "review before use"}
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
                <strong>{version.validation?.calculated ? "All routes passed OpenPyTEA" : "Calculation requires validation"}</strong>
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
