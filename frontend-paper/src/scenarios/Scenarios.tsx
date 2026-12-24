import { useState, useEffect, useRef } from "react";
import { request } from "../paper/api";
import { getBase } from "../api/client";
import { download, latest, pretty, type Task, type Project } from "../paper/model";
import { tr, useLocale } from "../i18n";
import "./scenarios.css";
import brexProject from "./brex/base.json";
import brexSettings from "./brex/settings.json";
import d01Project from "./d01/base.json";
import d01Settings from "./d01/settings.json";

type Scenario = {
  id: string;
  region: string;
  year: number;
  library: string;
  electricity_count: number;
  price_count: number;
};
type Choice = {
  id: string;
  region?: string;
  year?: number;
  quotes?: Record<string, string>;
  fx?: Record<string, number>;
  fx_note?: string;
  retain_base?: boolean;
  auto_match?: boolean;
  overrides?: Record<string, { value: number; unit: string; note?: string }>;
  proxies?: Record<string, string>;
};
type Settings = {
  indices: number[];
  scenarios: Choice[];
  finance: Record<string, number>;
  route_details: Record<
    string,
    { product_unit: string; currency?: string; units: Record<string, string> }
  >;
};
type Price = {
  id: string;
  item: string;
  consumer?: string;
  tariff?: string;
  voltage?: string;
  area?: string;
  value: number;
  unit: string;
  quality?: string;
};
type Row = {
  route: string;
  scenario: Scenario;
  status: string;
  unit: string;
  product: string;
  gaps: string[];
  notes: string[];
  reference?: Record<string, unknown>;
  reference_checks?: {
    metric: string;
    expected: number;
    actual: number | null;
    absolute_error: number | null;
    relative_error: number | null;
    configured_tolerance?: number;
    status: string;
  }[];
  reference_review?: boolean;
  estimated?: boolean;
  coverage?: {
    database_share_of_known: number | null;
    known_nonnegative_items: number;
    total_items: number;
  };
  error?: string;
  result?: { lcop: number };
  decisions: {
    field: string;
    original: number | null;
    final: number | null;
    source: string;
    target_unit?: string;
  }[];
};
type SummaryItem = { kind?: string; text: string; evidence?: string[] };
type RunSummary = {
  headline: string;
  key_findings?: SummaryItem[];
  anomalies?: SummaryItem[];
  cautions?: string[];
  model_status?: "completed" | "unavailable";
  model_note?: string;
  deterministic?: boolean;
};
type Run = { id: string; status: string; progress: string; rows: Row[]; summary?: RunSummary };
type RecordInfo = { id: string; paper_id?: string; created: number; count: number; status: string };

function settings(project: Project): Settings {
  const details: Settings["route_details"] = {};
  project.plants.forEach(({ plant }, i) => {
    details[i] = {
      product_unit: "",
      currency: plant.currency ?? "",
      units: Object.fromEntries(
        Object.keys(plant.variable_opex_inputs).map((k) => [k, k.includes("electricity") ? "kWh" : ""]),
      ),
    };
  });
  return {
    indices: project.plants.map((_, i) => i),
    scenarios: [],
    route_details: details,
    finance: {},
  };
}

function Results({ run, base }: { run: Run; base: string }) {
  const { locale } = useLocale();
  const l = (zh: string, en: string) => tr(locale, zh, en);
  const [summary, setSummary] = useState<RunSummary | undefined>(run.summary);
  const [summaryBusy, setSummaryBusy] = useState(false);
  const [summaryError, setSummaryError] = useState("");
  const summaryRequest = useRef("");
  useEffect(() => {
    setSummary(run.summary);
    setSummaryError("");
  }, [run.id, run.summary]);
  async function generateSummary() {
    if (!run.id) return;
    setSummaryBusy(true);
    setSummaryError("");
    try {
      const response = await request<{ summary: RunSummary }>(`/scenario-runs/${run.id}/summary`, { language: locale });
      setSummary(response.summary);
    } catch (e) {
      setSummaryError(e instanceof Error ? e.message : String(e));
    } finally {
      setSummaryBusy(false);
    }
  }
  useEffect(() => {
    if (run.id && !["running", "preview"].includes(run.status)) {
      const requestKey = `${run.id}:${locale}`;
      if (summaryRequest.current === requestKey) return;
      summaryRequest.current = requestKey;
      void generateSummary();
    }
    // Generate once when this result run becomes available.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run.id, run.status, locale]);
  const rows = run.rows;
  const blocked = rows.filter((r) => r.gaps.length > 0);
  const reasons = new Set(blocked.flatMap((r) => r.gaps));
  const noRuns = blocked.length > 0 && blocked.length === rows.length;
  const needModel =
    reasons.has("Main product and production") || reasons.has("Equipment or usable capital basis");
  const columns = Array.from(new Map(rows.map((r) => [r.scenario.id, r.scenario])).values());
  const routes = [...new Set(rows.map((r) => r.route))];
  const max = Math.max(0.00001, ...rows.map((r) => r.result?.lcop ?? 0));
  const comparable = new Set(rows.map((r) => r.product + " " + r.unit)).size === 1;
  return (
    <section className="card">
      <div className="paper-row">
        <h2>
          {noRuns
            ? "Calculation blocked · missing inputs"
            : run.status === "preview"
              ? "Matching review"
              : "Pre-tax LCOP"}
        </h2>
        {run.id && run.status !== "running" && (
          <a href={base + "/scenario-runs/" + run.id + "/export"}>
            {noRuns ? "Export diagnostics ↓" : "Export projects, evidence, CSV & SVG ↓"}
          </a>
        )}
      </div>
      <p role="status">
        {noRuns
          ? "0 / " + rows.length + " ready for calculation"
          : [run.status, run.progress].filter(Boolean).join(" · ")}{" "}
        · Capital, wages and land retain the base conditions.
      </p>
      {!noRuns && run.id && !["running", "preview"].includes(run.status) && (
        <section className="scenario-summary" aria-label="LCOP result summary">
          <div className="paper-row scenario-summary-head">
            <div>
              <h3>{l("结果总结", "Result summary")}</h3>
              <p className="scenario-summary-note">{l("程序计算事实优先。API 生成的解释仅供参考。", "Program facts are shown first. API-generated explanations are advisory.")}</p>
            </div>
            <span className="scenario-summary-status" role="status">
              {summaryBusy ? l("正在生成…", "Generating…") : summary ? l("已自动生成", "Generated automatically") : l("等待结果", "Waiting for result")}
            </span>
          </div>
          {summaryError && <p className="scenario-summary-error" role="alert">{summaryError}</p>}
          {summary && (
            <>
              <p className="scenario-summary-headline">{summary.headline}</p>
              {!!summary.key_findings?.length && (
                <div>
                  <strong>{l("关键结论", "Key findings")}</strong>
                  <ul className="scenario-summary-list">
                    {summary.key_findings.map((item, i) => <li key={i}>{item.text} {item.evidence?.length ? <small>({item.evidence.join(", ")})</small> : null}</li>)}
                  </ul>
                </div>
              )}
              {!!summary.anomalies?.length && (
                <div className="scenario-summary-warning">
                  <strong>{l("建议复核", "Review recommended")}</strong>
                  <ul className="scenario-summary-list">
                    {summary.anomalies.map((item, i) => <li key={i}>{item.text} {item.evidence?.length ? <small>({item.evidence.join(", ")})</small> : null}</li>)}
                  </ul>
                </div>
              )}
              {!!summary.cautions?.length && (
                <div><strong>{l("注意事项", "Cautions")}</strong><ul className="scenario-summary-list">{summary.cautions.map((item, i) => <li key={i}>{item}</li>)}</ul></div>
              )}
              {summary.model_note && <p className="scenario-summary-note">{summary.model_note}</p>}
            </>
          )}
        </section>
      )}
      {blocked.length > 0 && (
        <div role="alert">
          <strong>
            {blocked.length} of {rows.length} combinations lack required inputs.
          </strong>
          {needModel && (
            <p>
              Provide the main output and daily production, plus equipment or supported investment data
              in the paper draft. Regional prices cannot supply process quantities. Attach a supplement
              or specify assumptions in the paper chat.
            </p>
          )}
          {[...reasons].some((x) => x.includes("unit")) && (
            <p>
              Open Confirm units and currency under each route. Set the product unit and every input
              unit.
            </p>
          )}
          {[...reasons].some((x) => x.includes(": price")) && (
            <p>
              Supply missing prices in Price overrides, proxies and settings JSON. Retain base prices
              only works for existing values.
            </p>
          )}
          <ul>
            {[...reasons].map((g) => (
              <li key={g}>{g}</li>
            ))}
          </ul>
        </div>
      )}
      {!noRuns && run.status !== "preview" && (
        <div className="scenario-scroll">
          <table>
            <thead>
              <tr>
                <th>Route</th>
                {columns.map((s) => (
                  <th key={s.id}>
                    {s.region} · {s.year}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {routes.map((route) => (
                <tr key={route}>
                  <th>{route}</th>
                  {columns.map((s) => {
                    const row = rows.find((r) => r.route === route && r.scenario.id === s.id);
                    return (
                      <td key={s.id}>
                        {row?.result ? (
                          <>
                            <strong>{row.result.lcop.toFixed(5)}</strong> {row.unit} {row.product}
                            {comparable && (
                              <div
                                className="scenario-bar"
                                style={{ width: (100 * row.result.lcop) / max + "%" }}
                              />
                            )}
                          </>
                        ) : (
                          row?.error || row?.gaps.join(" · ") || "Pending"
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!comparable && <p>Different products or units. Review functional units separately.</p>}
      <h3>Price sources and gaps</h3>
      {rows.map((r, i) => (
        <details key={i} open={rows.length === 1}>
          <summary>
            {r.route} · {r.scenario.region} {r.scenario.year} ·{" "}
            {r.gaps.length ? r.gaps.length + " gaps" : (r.status ?? "matched")}
          </summary>
          {(r.gaps.length > 0 || r.error) && (
            <p role="alert">
              {r.error} {r.gaps.join(" · ")}
            </p>
          )}
          {r.estimated && (
            <p role="note">
              Engineering estimates applied. See assumptions below. These are not paper-reported values.
            </p>
          )}
          {r.coverage && (
            <p>
              Priced nonnegative inputs · {r.coverage.known_nonnegative_items} / {r.coverage.total_items}
              {" · "}Database share of known variable cost ·{" "}
              {r.coverage.database_share_of_known == null
                ? "—"
                : (r.coverage.database_share_of_known * 100).toFixed(1) + "%"}
            </p>
          )}
          {r.reference && (
            <details>
              <summary>
                Paper reference checks · {r.reference_review ? "review recommended" : r.status === "completed" ? "calculated" : "check at calculation"}
              </summary>
              <pre>{pretty(r.reference)}</pre>
              {r.reference_checks && (
                <>
                  <p>
                    Reference values are informational. They do not block LCOP when Tea Audit Agent has
                    completed the calculation.
                  </p>
                  <pre>{pretty(r.reference_checks)}</pre>
                </>
              )}
            </details>
          )}
          {r.notes.map((n) => (
            <p key={n}>{n}</p>
          ))}
          <table>
            <thead>
              <tr>
                <th>Parameter</th>
                <th>Original</th>
                <th>Final</th>
                <th>Source</th>
              </tr>
            </thead>
            <tbody>
              {r.decisions.map((d, j) => (
                <tr key={j}>
                  <td>{d.field}</td>
                  <td>{d.original ?? "—"}</td>
                  <td>
                    {d.final?.toPrecision(6) ?? "—"} {d.target_unit}
                  </td>
                  <td>{d.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <details>
            <summary>Quotes, worksheet rows and conversions</summary>
            <pre>{pretty(r.decisions)}</pre>
          </details>
        </details>
      ))}
    </section>
  );
}

export default function Scenarios({
  standalone = false,
  task,
  close,
}: {
  standalone?: boolean;
  task?: Task;
  close: () => void;
}) {
  const [project, setProject] = useState(task ? latest(task).project : undefined);
  const [form, setForm] = useState<Settings | undefined>(() =>
    task && latest(task).scenario_settings
      ? (latest(task).scenario_settings as Settings)
      : project
        ? settings(project)
        : undefined,
  );
  const [list, setList] = useState<Scenario[]>([]);
  const [history, setHistory] = useState<RecordInfo[]>([]);
  const [sid, select] = useState("");
  const [error, warn] = useState("");
  const [base, setBase] = useState("");
  const [busy, wait] = useState(false);
  const [result, show] = useState<Run>();
  const [tariffs, setTariffs] = useState<Record<string, Price[]>>({});
  const [advanced, edit] = useState("");
  const [autoAll, setAutoAll] = useState(false);
  const autoLaunch = useRef("");
  const locked = busy || result?.status === "running";
  useEffect(() => {
    getBase().then(setBase);
    request<{ scenarios: Scenario[] }>("/scenarios")
      .then((d) => setList(d.scenarios))
      .catch((e) => warn(String(e)));
    request<RecordInfo[]>("/scenario-runs")
      .then(setHistory)
      .catch((e) => warn(String(e)));
  }, []);
  useEffect(() => {
    if (!task || !project || !form || !list.length || autoLaunch.current === task.id) return;
    autoLaunch.current = task.id;
    const choices: Choice[] = list.map((scenario) => ({
      id: scenario.id,
      region: scenario.region,
      year: scenario.year,
      retain_base: true,
      ...(scenario.library === "CN"
        ? { auto_match: true, fx: { CNY: 1 / 7.2 }, fx_note: "Assumed 7.20 CNY/USD" }
        : {}),
    }));
    const batch: Settings = {
      ...form,
      indices: project.plants.map((_, i) => i),
      scenarios: choices,
    };
    setAutoAll(true);
    setForm(batch);
    request<Run>("/scenario-runs", {
      ...batch,
      project,
    })
      .then(show)
      .catch((e) => warn(String(e)))
      .finally(() => setAutoAll(false));
  }, [task, project, form, list]);
  useEffect(() => {
    if (result?.status !== "running") return;
    const timer = setTimeout(
      () =>
        request<Run>("/scenario-runs/" + result.id)
          .then(show)
          .catch((e) => {
            warn(String(e));
            show(undefined);
          }),
      800,
    );
    return () => clearTimeout(timer);
  }, [result]);
  useEffect(() => {
    if (!result?.id || result.status === "running") return;
    request<RecordInfo[]>("/scenario-runs")
      .then(setHistory)
      .catch((e) => warn(String(e)));
  }, [result?.id, result?.status]);
  const selected = form?.scenarios.map((s) => s.id).join("|");
  useEffect(() => {
    for (const id of selected?.split("|") ?? []) {
      if (id.startsWith("CN:") && !tariffs[id])
        request<Price[]>("/scenarios/prices?id=" + encodeURIComponent(id))
          .then((data) =>
            setTariffs((old) => ({ ...old, [id]: data.filter((q) => q.item === "electricity") })),
          )
          .catch((e) => warn(String(e)));
    }
  }, [selected, tariffs]);
  function change(next: Settings) {
    setForm(next);
    show(undefined);
    warn("");
    edit("");
  }
  function patch(i: number, patch: Partial<Choice>) {
    if (form)
      change({ ...form, scenarios: form.scenarios.map((s, j) => (j === i ? { ...s, ...patch } : s)) });
  }
  function add() {
    if (!form || !sid) return;
    change({
      ...form,
      scenarios: [
        ...form.scenarios,
        sid === "custom"
          ? { id: sid, region: "Contract", year: 2024 }
          : { id: sid, ...(sid.startsWith("CN:") ? { auto_match: true } : {}) },
      ],
    });
    select("");
  }
  async function calculate(mode: string) {
    if (!form || !project) return;
    warn("");
    wait(true);
    try {
      const batch = {
        ...form,
        project,
      };
      const review = await request<Run>("/scenarios/resolve", batch);
      if (mode === "review" || review.rows.every((row) => row.gaps.length > 0)) {
        show(review);
        return;
      }
      show(await request<Run>("/scenario-runs", batch));
    } catch (e) {
      warn(String(e));
    } finally {
      wait(false);
    }
  }
  async function load(file: File | undefined, isProject: boolean) {
    if (!file) return;
    try {
      const data = JSON.parse(await file.text());
      if (isProject) {
        if (!data.project || !data.plants?.length) throw Error("Select a project.json with plants");
        const initial = settings(data);
        setProject(data);
        change(initial);
      } else apply(data);
    } catch (e) {
      warn(String(e));
    }
  }
  function apply(data: Settings) {
    if (
      !project ||
      !Array.isArray(data.indices) ||
      !Array.isArray(data.scenarios) ||
      !data.finance ||
      data.indices.some((i) => !Number.isInteger(i) || !project.plants[i]) ||
      data.scenarios.some((s) => !s || typeof s.id !== "string") ||
      project.plants.some((_, i) => !data.route_details?.[i]?.units)
    )
      throw Error("Check settings against this project.");
    change({
      indices: data.indices,
      scenarios: data.scenarios,
      finance: data.finance,
      route_details: data.route_details,
    });
  }
  return (
    <div className="paper scenario">
      <div className="paper-row paper-toolbar">
        <div className="paper-actions">
          <button className="paper-link" onClick={close}>
            {standalone ? "← Project" : "← Paper extraction"}
          </button>
          <h1>Regional LCOP comparison</h1>
        </div>
        <select
          aria-label="Run history"
          value={result?.id ?? ""}
          onChange={(e) => {
            if (e.target.value)
              request<Run>("/scenario-runs/" + e.target.value)
                .then(show)
                .catch((e) => warn(String(e)));
          }}
        >
          <option value="">Run history</option>
          {history
            .filter((r) => !task || r.paper_id === task.id)
            .map((r) => (
              <option key={r.id} value={r.id}>
                {new Date(r.created).toLocaleString()} · {r.count} runs
              </option>
            ))}
        </select>
      </div>
      {error && <p role="alert">{error}</p>}
      {task && (
        <section className="card paper-all-scenarios">
          <h2>All available economic scenarios</h2>
          <p>
            Automatically running {list.length} region–year cases across {project?.plants.length ?? 0} routes.
            CN prices use the available tariff match and 7.20 CNY/USD. EU prices use the workbook's
            regional electricity band. Unmatched inputs retain the paper basis, with their sources and
            assumptions included in the report.
          </p>
          {autoAll && <p role="status">Preparing the full comparison…</p>}
        </section>
      )}
      <div className="scenario-grid">
        {!task && <aside className="card paper-stack">
          <h2>1 · Technical routes</h2>
          {!task && !project && (
            <div>
              <button
                className="btn-secondary"
                onClick={() => {
                  setProject(brexProject as unknown as Project);
                  change(brexSettings as Settings);
                }}
              >
                Load BREX wet example
              </button>
              <p>
                Illustrative only · Shanghai 2021 and Beijing 2023. Assumed 50% black mass yield. Only
                sulfuric acid prices vary.
              </p>
              <button
                className="btn-primary"
                onClick={() => {
                  setProject(d01Project as unknown as Project);
                  change(d01Settings as Settings);
                }}
              >
                Load D01 example
              </button>
              <p>
                Two CO routes · Jiangsu, Germany and a contract tariff · 2024. Select Run LCOP to
                calculate all six results.
              </p>
            </div>
          )}
          {!task && (
            <label>
              Base project.json
              <input type="file" accept=".json" onChange={(e) => load(e.target.files?.[0], true)} />
            </label>
          )}
          {project && form && (
            <>
              <strong>{project.project.name}</strong>
              {project.project.name === brexProject.project.name && (
                <p>{brexProject.project.description}</p>
              )}
              {project.plants.map((r, i) => {
                const d = form.route_details[i];
                const update = (patch: Partial<typeof d>) =>
                  change({ ...form, route_details: { ...form.route_details, [i]: { ...d, ...patch } } });
                return (
                  <div key={i}>
                    <label>
                      <input
                        type="checkbox"
                        checked={form.indices.includes(i)}
                        onChange={(e) =>
                          change({
                            ...form,
                            indices: e.target.checked
                              ? [...form.indices, i]
                              : form.indices.filter((n) => n !== i),
                          })
                        }
                      />{" "}
                      {r.name}
                    </label>
                    <details>
                      <summary>Confirm units and currency</summary>
                      <label>
                        Base currency
                        <input
                          value={r.plant.currency || d.currency || ""}
                          disabled={!!r.plant.currency}
                          placeholder="USD"
                          onChange={(e) => update({ currency: e.target.value.toUpperCase() })}
                        />
                      </label>
                      <label>
                        Product unit
                        <input
                          value={d.product_unit}
                          placeholder="kg"
                          onChange={(e) => update({ product_unit: e.target.value })}
                        />
                      </label>
                      {Object.entries(d.units).map(([k, u]) => (
                        <label key={k}>
                          {k} per operating day
                          <input
                            value={u}
                            placeholder="kg, m3 or kWh"
                            onChange={(e) => update({ units: { ...d.units, [k]: e.target.value } })}
                          />
                        </label>
                      ))}
                    </details>
                  </div>
                );
              })}
              <h2>2 · Regional prices</h2>
              <div className="paper-row">
                <select
                  value={sid}
                  aria-label="Region and year"
                  onChange={(e) => select(e.target.value)}
                >
                  <option value="">{list.length ? "Region and year" : "Reading workbooks…"}</option>
                  <option value="custom">Custom scenario</option>
                  {list.map((s) => (
                    <option key={s.id} disabled={form.scenarios.some((x) => x.id === s.id)} value={s.id}>
                      {s.library} · {s.region} {s.year} · {s.electricity_count} tariffs
                    </option>
                  ))}
                </select>
                <button className="btn-secondary" disabled={!sid} onClick={add}>
                  Add
                </button>
              </div>
              {form.scenarios.map((s, i) => (
                <div className="paper-case" key={i}>
                  <div className="paper-row">
                    <strong>{s.id}</strong>
                    <button
                      className="paper-link"
                      onClick={() =>
                        change({ ...form, scenarios: form.scenarios.filter((_, j) => j !== i) })
                      }
                    >
                      Remove
                    </button>
                  </div>
                  {s.id === "custom" && (
                    <div className="paper-row">
                      <input
                        aria-label="Region"
                        value={s.region}
                        onChange={(e) => patch(i, { region: e.target.value })}
                      />
                      <input
                        type="number"
                        aria-label="Year"
                        value={s.year}
                        onChange={(e) => patch(i, { year: +e.target.value })}
                      />
                    </div>
                  )}
                  {s.id.startsWith("CN:") && (
                    <>
                      {tariffs[s.id]?.length === 0 && (
                        <p>
                          No local electricity tariff. If electricity is used, supply a contract rate or
                          retain a documented base price.
                        </p>
                      )}
                      <select
                        disabled={tariffs[s.id]?.length === 0}
                        aria-label="Tariff"
                        value={s.quotes?.electricity ?? ""}
                        onChange={(e) =>
                          patch(i, { quotes: { ...s.quotes, electricity: e.target.value } })
                        }
                      >
                        <option value="">Choose tariff</option>
                        {tariffs[s.id]?.map((t) => (
                          <option key={t.id} value={t.id}>
                            {[
                              t.area,
                              t.consumer,
                              t.tariff,
                              t.voltage,
                              t.value.toFixed(4),
                              t.unit,
                              t.quality,
                            ].join(" · ")}
                          </option>
                        ))}
                      </select>
                      <label>
                        USD per CNY
                        <input
                          type="number"
                          step="any"
                          value={s.fx?.CNY ?? ""}
                          onChange={(e) =>
                            patch(i, {
                              fx: e.target.value ? { CNY: +e.target.value } : {},
                              fx_note: "User-entered conversion",
                            })
                          }
                        />
                      </label>
                    </>
                  )}
                  <label>
                    Contract electricity · USD/kWh
                    <input
                      type="number"
                      step="any"
                      placeholder="Use matched price"
                      value={s.overrides?.electricity?.value ?? ""}
                      onChange={(e) => {
                        const overrides = { ...s.overrides };
                        if (e.target.value)
                          overrides.electricity = { value: +e.target.value, unit: "USD/kWh" };
                        else delete overrides.electricity;
                        patch(i, { overrides });
                      }}
                    />
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      checked={!!s.retain_base}
                      onChange={(e) => patch(i, { retain_base: e.target.checked })}
                    />{" "}
                    Retain base prices for unmatched items
                  </label>
                </div>
              ))}
              <h2>3 · Common finance</h2>
              {["interest_rate", "project_lifetime", "tax_rate"].map((key) => (
                <label key={key}>
                  {key.replaceAll("_", " ")}
                  {key === "project_lifetime" ? " · years" : " · fraction"}
                  <input
                    type="number"
                    step="any"
                    value={form.finance[key] ?? ""}
                    placeholder="Keep original"
                    onChange={(e) => {
                      const finance = { ...form.finance };
                      if (e.target.value) finance[key] = +e.target.value;
                      else delete finance[key];
                      change({ ...form, finance });
                    }}
                  />
                </label>
              ))}
              <details>
                <summary>Price overrides, proxies and settings JSON</summary>
                <p>
                  Use overrides keyed by material, with value and unit. Add a reason under proxies to
                  approve a matching chemical price.
                </p>
                <textarea
                  rows={10}
                  value={advanced || pretty(form)}
                  onChange={(e) => edit(e.target.value)}
                />
                <button
                  className="btn-secondary"
                  onClick={() => {
                    try {
                      apply(JSON.parse(advanced));
                    } catch (e) {
                      warn(String(e));
                    }
                  }}
                >
                  Apply edited settings
                </button>
              </details>
              <button className="paper-link" onClick={() => download("settings.json", pretty(form))}>
                Download settings ↓
              </button>
              <label>
                Load settings JSON
                <input type="file" accept=".json" onChange={(e) => load(e.target.files?.[0], false)} />
              </label>
            </>
          )}
        </aside>}
        <main className="paper-stack">
          <section className="card">
            <h2>{task ? "Full comparison progress" : "Review & run"}</h2>
            {!task && <p>
              Review material specifications and select tariffs before running. Partial localization
              keeps capital and fixed labor on the base cost basis. European bands use annual purchased
              electricity.
            </p>}
            <div className="paper-row">
              <strong>
                {(form?.indices.length ?? 0) * (form?.scenarios.length ?? 0)} route–scenario combinations
              </strong>
              {!task && <div className="paper-actions">
                <button
                  className="btn-secondary"
                  disabled={locked || !form?.scenarios.length || !form.indices.length}
                  onClick={() => calculate("review")}
                >
                  Review inputs
                </button>
                <button
                  className="btn-primary"
                  disabled={locked || !form?.scenarios.length || !form.indices.length}
                  onClick={() => calculate("run")}
                >
                  Run LCOP
                </button>
              </div>}
            </div>
            <p>
              CN electricity uses the library tariff with the strongest available match, preferring
              commercial two-part 110 kV data. EU electricity uses the workbook band matched to annual
              consumption. Other unmatched costs retain the paper basis only when explicitly enabled.
            </p>
          </section>
          {result?.id &&
            result.rows.some((r) => !r.gaps.length && r.status !== "completed") &&
            ["partial", "failed", "cancelled"].includes(result.status) && (
              <button
                className="btn-secondary"
                onClick={() =>
                  request<Run>("/scenario-runs/" + result.id + "/retry", {})
                    .then(show)
                    .catch((e) => warn(String(e)))
                }
              >
                Retry unfinished runs with saved inputs
              </button>
            )}
          {result && <Results run={result} base={base} />}
        </main>
      </div>
    </div>
  );
}
