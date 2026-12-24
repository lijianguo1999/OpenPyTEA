import { useEffect, useState } from "react";
import BatchPath from "./BatchPath";
import BatchProgress from "./BatchProgress";
import { parseYears, progressUrl, resultUrl, savedResults, setupUrl, sourceVersion } from "./workflow";
import {
  api,
  num,
  pct,
  group,
  route,
  experiments,
  csv,
  compare,
  type Point,
  type Data,
} from "./model";
import { Waterfall, Risk, Stack, Geo, Distribution } from "./Charts";
import "./dashboard.css";
import "../regional/analysis.css";
import { tr, useLocale } from "../i18n";

const offline = document.getElementById("batch-data")?.textContent;
const attachments = JSON.parse(
  document.getElementById("downloads")?.textContent || "{}",
) as Record<string, string>;
const tabs = [
  "区域总览",
  "技术对比",
  "成本构成",
  "不确定性",
  "数据质量",
  "情景明细",
  "报告与导出",
];
const fields: Record<string, string> = {
  p50: "LCOP 中位数",
  p05: "LCOP P5",
  p95: "LCOP P95",
  mean: "平均成本",
  cv: "变异系数",

  coverage: "当地直接覆盖率",
};
const exportsList = {
  summary: "全部情景 CSV",
  economic_profile: "经济参数",
  scenario_profile: "适配记录",
  data: "分析数据",
  results: "计算结果",
  regions: "地区成本区间图",
  report: "综合研究报告",
  methodology: "方法与假设",
  lcop_comparison: "LCOP 与配对比较",
  economic_coverage: "地区覆盖与缺口",
  uncertainty_analysis: "不确定性分析",
  parameter_mapping: "参数映射",
  dashboard: "离线工作台",
  archive: "完整资料包（含图表）",
};
function select(
  label: string,
  value: string,
  opts: Record<string, string>,
  change: (v: string) => void,
) {
  return (
    <label>
      {label}
      <select
        aria-label={label}
        value={value}
        onChange={(e) => change(e.target.value)}
      >
        {Object.entries(opts).map(([k, v]) => (
          <option key={k} value={k}>
            {v}
          </option>
        ))}
      </select>
    </label>
  );
}

type Run = {
  paper: string;
  analysis_id: string;
  source: string;
  run_id: string;
  year: number;
  regions: number;
  samples: number;
};
type AnalysisSummary = {
  headline: string;
  key_findings?: { text: string }[];
  anomalies?: { text: string }[];
  cautions?: string[];
  model_note?: string;
};
const params = new URLSearchParams(location.search);
const sourceNames: Record<string, string> = {
  annual: "年度",
  demo: "演示",
  regional: "通用",
};
function normalize(d: Data) {
  if (!d.routes) {
    const routes = d.regions
      .find((r) => r.rows.length)!
      .rows.map((x) => ({
        id: x.route,
        name: route(x),
        annual_t: 34000,
        product: "CO_kg",
      }));
    Object.assign(d, {
      routes,
      paper: "D01",
      name: "CO₂ 转化制 CO",
      unit: "USD/t CO",
      rank: true,
      paired: true,
      notes: [],
      source: "annual",
      grade: "B",
    });
    for (const r of d.regions) {
      r.comparisons = r.rows.length
        ? [{ a: routes[0].id, b: routes[1].id, stats: r.pairs }]
        : [];
      r.rows.forEach((x, i) => {
        x.status = r.status;
        x.attribution = { method: "解析 Shapley" };
        x.waterfall = {
          base: d.baseline[i],
          changes: Object.fromEntries(
            x.params.map((m) => [
              m.key,
              x.cost[m.key] * (1 - m.original / m.value),
            ]),
          ),
        };
      });
    }
  }
  return d;
}
export default function Dashboard() {
  const paper = params.get("analysis") || params.get("batch") || "D01";
  const id = params.get("job");
  if (id && !offline && !params.get("id")) {
    const years = parseYears(params.get("years") || params.get("year"));
    return <BatchProgress batch={{ id, paper, years }} />;
  }
  return <ResultsWorkspace />;
}

function ResultsWorkspace() {
  const { locale } = useLocale();
  const l = (zh: string, en: string) => tr(locale, zh, en);
  const [data, setData] = useState<Data | null>(() =>
    offline ? normalize(JSON.parse(offline)) : null,
  );
  const [runs, setRuns] = useState<Run[]>([]);
  const [paper, setPaper] = useState(
    params.get("analysis") || params.get("batch") || "D01",
  );
  const [year, setYear] = useState(Number(params.get("year") || 2024));
  const [id, setId] = useState(params.get("id") || "");
  const [run, setRun] = useState(params.get("run") || "");
  const [err, error] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [originJob, setOriginJob] = useState(params.get("fromJob") || params.get("job"));
  const years = parseYears(params.get("years"));
  const batch = originJob ? { id: originJob, paper, years: years.length ? years : [year] } : undefined;
  const saved = batch && savedResults(batch);
  useEffect(() => {
    if (offline) return;
    const c = new AbortController();
    fetch(api, { signal: c.signal })
      .then((r) => {
        if (!r.ok) throw Error("读取批次失败");
        return r.json();
      })
      .then(list => { if (!c.signal.aborted) { setRuns(list); setLoaded(true); } })
      .catch((e) => {
        if (!c.signal.aborted) error(String(e));
      });
    return () => c.abort();
  }, []);
  const choices = runs.filter((r) => r.paper === paper && r.year === year);
  const full = choices.filter((x) => x.regions === 82);
  const current = id
    ? choices.find((v) => v.analysis_id === id)
    : run
      ? choices.find((v) => v.run_id === run)
      : params.get("full") === "false"
        ? choices[0]
        : full.find(
            (r) =>
              r.source ===
              (params.get("batch") === "D01" ? "annual" : "regional"),
          ) ||
          full[0] ||
          choices[0];
  const active = current?.analysis_id;
  useEffect(() => {
    if (offline || !active) return;
    const c = new AbortController();
    fetch(api + "/" + active, { signal: c.signal })
      .then((r) => {
        if (!r.ok) throw Error("批次不可用");
        return r.json();
      })
      .then((d) => {
        if (c.signal.aborted) return;
        if (d.analysis_id !== active || d.year !== year || paper !== d.paper)
          throw Error("批次不匹配");
        setData(normalize(d));
      })
      .catch((e) => {
        if (!c.signal.aborted) error(String(e));
      });
    return () => c.abort();
  }, [active, paper, year]);
  useEffect(() => {
    if (offline) return;
    document.title = (data?.name || "Tea Audit Agent") + (locale === "en" ? " · Paper LCOP results" : " · 论文 LCOP 结果");
    if (active) history.replaceState(null, "", resultUrl(paper, year, active, batch));
  }, [active, paper, year, data, locale, batch?.id]);

  const change = (p: string, y: number, next = "") => {
    const fromBatch = p === paper && saved?.results[y]?.analysis_id;
    if (fromBatch && !next) next = fromBatch;
    if (!fromBatch || next !== fromBatch) setOriginJob(null);
    setData(null);
    error("");
    setId(next);
    setRun("");
    setPaper(p);
    setYear(y);
    const nextQuery = new URLSearchParams({ analysis: p, year: String(y) });
    if (next) nextQuery.set("id", next);
    history.replaceState(
      null,
      "",
      "?" + nextQuery,
    );
  };
  const setup = sourceVersion(paper) && setupUrl(paper, batch?.years ?? [year]);
  const header = !offline && <header><div className="b-wrap">
    <BatchPath paper={paper} years={batch?.years ?? [year]} step="results" />
    {batch && <a href={progressUrl(batch)}>{l("查看批次进度", "Batch progress")}</a>}
    {setup && <a className="b-primary" href={setup}>{l("重新配置", "Reconfigure")}</a>}
  </div></header>;
  const controls = !offline && (
    <div className="b-year">
      {select(
        l("论文", "Paper"),
        paper,
        Object.fromEntries(
          [...new Set([paper, ...runs.map((v) => v.paper)])]
            .sort()
            .map((k) => [k, k.startsWith("paper-") ? l("论文版本 · ", "Version · ") + k.slice(-8) : k]),
        ),
        (v) => change(v, year),
      )}
      <div role="group" aria-label="经济情景年份">
        {[2021, 2022, 2023, 2024].map((y) => (
          <button
            key={y}
            disabled={year === y}
            aria-pressed={year === y}
            onClick={() => change(paper, y)}
          >
            {y}
          </button>
        ))}
      </div>
      {choices.length > 0 &&
        select(
          l("批次", "Run"),
          active || "",
          Object.fromEntries(
            choices.map((v) => [
              v.analysis_id,
              (locale === "en" ? v.source : sourceNames[v.source]) +
                " · " +
                v.regions +
                l(" 地区 · ", " regions · ") +
                num(v.samples, 0) +
                l(" 次 · ", " samples · ") +
                v.analysis_id.slice(0, 6),
            ]),
          ),
          (v) => change(paper, year, v),
        )}
    </div>
  );
  return (
    <div className="batch-app regional-analysis">
      {header}
      {data && (offline || data.analysis_id === active) ? (
        <Board
          key={data.analysis_id}
          data={data}
          controls={controls}
        />
      ) : (
        <div className="b-wrap">
          <div className="b-title">
            <div className="regional-analysis-heading">
              <h1>{l("论文 LCOP 结果", "Paper LCOP results")}</h1>

            </div>
            {controls}
          </div>
          {err ? <section role="alert">{err}</section> :
            <section role="status">{active || !loaded ? l("读取分析结果…", "Loading analysis results…") :
              l("该年份没有匹配的结果，请选择其他年份或批次。", "No matching results. Select another year or run.")}</section>}
        </div>
      )}
    </div>
  );
}
function Board({
  data,
  controls,
}: {
  data: Data;
  controls: React.ReactNode;
}) {
  const { locale } = useLocale();
  const l = (zh: string, en: string) => tr(locale, zh, en);
  const [summary, setSummary] = useState<AnalysisSummary>();
  const [summaryStatus, setSummaryStatus] = useState("正在生成结果总结…");
  useEffect(() => {
    if (offline) {
      setSummaryStatus(l("离线结果暂不支持自动总结", "Automatic summaries are unavailable for offline results"));
      return;
    }
    let active = true;
    setSummary(undefined);
    setSummaryStatus(l("正在生成结果总结…", "Generating result summary…"));
    const timer = window.setTimeout(() => {
    fetch(`/api/regional-tea/analyses/${encodeURIComponent(data.analysis_id)}/summary?language=${locale}`, { method: "POST" })
      .then(async (response) => {
        const value = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(typeof value.detail === "string" ? value.detail : l("总结暂时不可用", "Summary is temporarily unavailable"));
        return value as AnalysisSummary;
      })
      .then((value) => {
        if (!active) return;
        setSummary(value);
        setSummaryStatus(l("已自动生成", "Generated automatically"));
      })
      .catch((error: unknown) => {
        if (!active) return;
        setSummaryStatus(error instanceof Error ? error.message : l("总结暂时不可用", "Summary is temporarily unavailable"));
      });
    }, 0);
    return () => { active = false; window.clearTimeout(timer); };
  }, [data.analysis_id, locale]);
  const first = data.routes[0].id,
    rank = data.rank;
  const options =
    data.regions.find((r) => r.comparisons.length)?.comparisons ?? [];
  const [pairIndex, setPair] = useState("0");
  const [warnings, onlyWarnings] = useState(false);
  const pair = options[+pairIndex];
  const pairLabel = pair ? pair.a + " 较 " + pair.b + " 低的概率" : "";
  const tabLabels = locale === "zh-CN"
    ? tabs
    : ["Overview", "Technology comparison", "Cost breakdown", "Uncertainty", "Data quality", "Scenario details", "Reports & exports"];
  const initial = data.source === "regional" ? "all" : "primary";
  const [tab, setTab] = useState(0);
  const [land, area] = useState("");
  const [tech, selectTech] = useState(first);
  const [origin, setOrigin] = useState("");
  const [status, setStatus] = useState(initial);
  const [exp, setExp] = useState("E4");
  const [metric, setMetric] = useState("p50");
  const [sort, setSort] = useState("p50");
  const [limit, setLimit] = useState("10");
  const [query, search] = useState("");
  const [min, coverage] = useState("0");
  const [detail, open] = useState("");
  const [relative, setRelative] = useState(false);
  const [selected, choose] = useState<string[]>([]);
  useEffect(() => {
    const close = (e: KeyboardEvent) => {
      if (e.key === "Escape") open("");
    };
    document.addEventListener("keydown", close);
    return () => document.removeEventListener("keydown", close);
  }, []);
  const regionsForPair = data.regions.map((r) => ({
    ...r,
    pairs: r.comparisons[+pairIndex]?.stats ?? {},
  }));
  const all = regionsForPair.flatMap((r) =>
    r.rows.map((x) => ({
      r,
      x,
      id: r.id + "/" + x.route,
      name: r.name + " · " + route(x),
      s: x.stats[exp],
    })),
  );
  const chosen = all.filter((p) => selected.includes(p.id));
  const regions = regionsForPair.filter(
    (r) =>
      r.id.startsWith(land) &&
      (r.id + r.name).toLowerCase().includes(query.trim().toLowerCase()),
  );
  const by = (p: Point) =>
    sort === "width" ? p.s.p95 - p.s.p05 : p.s[sort as "p50" | "p95" | "cv"];
  const rows = all
    .filter(
      (p) =>
        regions.includes(p.r) &&
        (status === "all" || p.x.status === status) &&
        (!tech || p.x.route === tech) &&
        (!origin || p.x.params.some((m) => m.match === origin)) &&
        (!warnings || p.x.params.some((m) => m.warning)) &&
        (min === "0" || p.x.coverage.local * 100 >= +min),
    )
    .sort((a, b) => (rank ? by(a) - by(b) : 0));
  const covered = rows.filter((p) => Number.isFinite(p.x.coverage.local));
  const locations = [...new Set(rows.map((p) => p.r))];
  const minRow = rows.reduce<Point | undefined>(
    (a, p) => (!a || a.s.p50 > p.s.p50 ? p : a),
    undefined,
  );
  const top = rows.slice(0, +limit);
  const mapRoute = tech || rows[0]?.x.route || first;
  const mapRows = rows.filter((p) => p.x.route === mapRoute);
  const picked = all.find((p) => p.id === detail);
  const visible = chosen.length
    ? chosen
    : pair
      ? all.filter(
          (p) => p.r === minRow?.r && [pair.a, pair.b].includes(p.x.route),
        )
      : rows.slice(0, 2);
  const go = (i: number) => {
    setTab(i);
    window.scrollTo(0, 0);
  };
  const toggle = (id: string) =>
    choose(
      selected.includes(id)
        ? selected.filter((x) => x !== id)
        : [...selected, id],
    );
  const check = (p: Point) => (
    <input
      type="checkbox"
      aria-label={"选择" + p.name}
      checked={selected.includes(p.id)}
      disabled={selected.length >= 8 && !selected.includes(p.id)}
      onChange={() => toggle(p.id)}
    />
  );
  const low = Math.floor(Math.min(...top.map((p) => p.s.p05)) / 100) * 100;
  const hi = Math.max(
    low + 100,
    Math.ceil(Math.max(...top.map((p) => p.s.p95)) / 100) * 100,
  );
  const pos = (v: number) => (100 * (v - low)) / (hi - low) + "%";
  const table = (list: Point[]) => (
    <div className="b-scroll">
      <table>
        <thead>
          <tr>
            {[
              "选",
              "地区",
              "技术",
              "组别",
              "P5",
              "P50",
              "P95",
              "CV",
              ...(pair ? [pairLabel] : []),
              "直接覆盖",
              "",
            ].map((k) => (
              <th key={k}>{k}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {list.map((p) => (
            <tr key={p.id}>
              <td>{check(p)}</td>
              <td>
                {p.x.params.some((m) => m.warning) ? "⚠ " : ""}
                {p.r.name}
              </td>
              <td>{route(p.x)}</td>
              <td>{group[p.x.status]}</td>
              <td>{num(p.s.p05, 2)}</td>
              <td>
                <b>{num(p.s.p50, 2)}</b>
              </td>
              <td>{num(p.s.p95, 2)}</td>
              <td>{pct(p.s.cv)}</td>
              {pair && <td>{pct(compare(p.r, exp), 2)}</td>}
              <td>{pct(p.x.coverage.local)}</td>
              <td>
                <button onClick={() => open(p.id)}>溯源 ↗</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
  const main = () => (
    <>
      <div className="b-grid">
        <section>
          <div className="b-head">
            <h2>区域分布</h2>
            {select(
              "指标",
              metric,
              pair ? { ...fields, probability: pairLabel } : fields,
              setMetric,
            )}
          </div>
          <small>
            {mapRoute} {metric === "coverage" ? "E0" : exp}{" "}
            {["probability", "coverage", "cv"].includes(metric)
              ? "%"
              : data.unit}
          </small>
          <Geo
            rows={mapRows}
            regions={mapRows.map((p) => p.r)}
            unit={data.unit}
            pairLabel={pairLabel}
            exp={exp}
            metric={metric}
            pick={(id) => open(mapRows.find((p) => p.r.id === id)?.id || "")}
          />
        </section>
        <section>
          <div className="b-head">
            <h2>成本区间</h2>
            <div className="b-tools">
              {rank &&
                select(
                  "排序",
                  sort,
                  {
                    p50: "按 P50",
                    p95: "按 P95",
                    cv: "按 CV",
                    width: "按区间宽度",
                  },
                  setSort,
                )}
              {select(
                "显示",
                limit,
                { "10": "前 10", "20": "前 20", "100000": "全部" },
                setLimit,
              )}
            </div>
          </div>
          <small>
            {rank ? "从低到高" : "按地区代码"} <span className="b-dot" /> P50 ━
            P5 至 P95 / {data.unit}
          </small>
          <div className="b-rank">
            {top.map((p, i) => (
              <button
                key={p.id}
                title={
                  p.name +
                  "  " +
                  num(p.s.p05) +
                  " – " +
                  num(p.s.p95) +
                  " / CV " +
                  pct(p.s.cv)
                }
                onClick={() => open(p.id)}
              >
                <em>{rank ? String(i + 1).padStart(2, "0") : ""}</em>
                <span>
                  {p.x.params.some((m) => m.warning) ? "⚠ " : ""}
                  {tech ? p.r.name : p.name}
                </span>
                <div className={"b-track " + p.x.route}>
                  <i
                    style={{
                      left: pos(p.s.p05),
                      width: pos(p.s.p95 + low - p.s.p05),
                    }}
                  />
                  <b style={{ left: pos(p.s.p50) }} />
                </div>
                <strong>{num(p.s.p50)}</strong>
              </button>
            ))}
          </div>
          <div className="b-axis">
            <span>{num(low, 0)}</span>
            <span>{num((low + hi) / 2, 0)}</span>
            <span>{num(hi, 0)}</span>
          </div>
        </section>
      </div>
      {pair && (
        <section>
          <div className="b-head">
            <h2>技术优势概率</h2>
            <small>同地区配对 / 点击色块查看详情</small>
          </div>
          <div className="b-legend">
            {pair.b} 较低 <i /> {pair.a} 较低
          </div>
          <div className="b-heat">
            {locations.map((r) => {
              const v = compare(r, exp);
              return (
                <button
                  key={r.id}
                  onClick={() => open(rows.find((p) => p.r === r)!.id)}
                  style={{
                    background:
                      v >= 0.5
                        ? "rgba(7,119,112," + (0.1 + 0.9 * (2 * v - 1)) + ")"
                        : "rgba(67,99,164," + (0.1 + 0.9 * (1 - 2 * v)) + ")",
                    color: Math.abs(v - 0.5) > 0.26 ? "white" : "#122943",
                  }}
                >
                  <span>{r.name}</span>
                  <b>{pct(v, 2)}</b>
                </button>
              );
            })}
          </div>
          <small>{pairLabel}，平局单列。跨地区不计算胜率。</small>
        </section>
      )}
    </>
  );
  return (
    <>
      {offline && <header><div className="b-wrap"><strong>Tea Audit Agent</strong><small>离线数据</small></div></header>}
      <div className="b-wrap b-body">
        <div className="b-title">
          <div className="regional-analysis-title-info">
            <small>
              <span>{!data.paper.startsWith("paper-") && data.paper + " / "}{data.name} / {data.year}</span>
            </small>
            <div className="regional-analysis-heading">
              <h1>{l("论文 LCOP 结果", "Paper LCOP results")}</h1>
              <button onClick={() => go(1)}>{l("对比清单", "Compare list")} {selected.length}</button>
            </div>
            <small>
                {locale === "zh-CN" ? `${num(data.samples, 0)} 次抽样` : `${num(data.samples, 0)} samples`} · {data.unit} · {l("证据等级", "Evidence grade")} {data.grade} {data.historical ? l(" · 历史快照", " · Historical snapshot") : ""}
            </small>
          </div>
          {controls}
        </div>
        <section className="b-result-summary" aria-label="LCOP 结果总结" aria-live="polite">
          <div className="b-result-summary-head">
            <div>
              <h2>{l("结果总结", "Result summary")}</h2>
              <small>{l("总结随分析结果自动生成。异常提示用于复核，不会更改计算结果。", "Generated with the analysis. Anomaly notes support review and do not change calculated results.")}</small>
            </div>
            <span role="status">{summaryStatus}</span>
          </div>
          {summary && <>
            <strong className="b-result-summary-title">{summary.headline}</strong>
            {!!summary.key_findings?.length && <div><h3>{l("关键结论", "Key findings")}</h3><ul>{summary.key_findings.map((item, i) => <li key={i}>{item.text}</li>)}</ul></div>}
            {!!summary.anomalies?.length && <div className="b-result-summary-warning"><h3>{l("建议复核", "Review recommended")}</h3><ul>{summary.anomalies.map((item, i) => <li key={i}>{item.text}</li>)}</ul></div>}
            {!!summary.cautions?.length && <div><h3>{l("注意事项", "Cautions")}</h3><ul>{summary.cautions.map((item, i) => <li key={i}>{item}</li>)}</ul></div>}
            {summary.model_note && <small>{summary.model_note}</small>}
          </>}
        </section>
        <div>
          <nav aria-label={l("LCOP 分析视图", "LCOP analysis views")}>
            {tabLabels.map((t, i) => (
              <button key={tabs[i]} data-active={i === tab} aria-current={i === tab ? "page" : undefined} onClick={() => go(i)}>
                {t}
              </button>
            ))}
          </nav>
          {tab !== 6 && (
            <div className="b-filters">
              {select(
                "地区",
                land,
                { "": "全部地区", CN: "中国", EU: "欧洲" },
                area,
              )}
              {select(
                "分组",
                status,
                { ...group, all: "全部可计算地区" },
                setStatus,
              )}
              {select(
                "路线",
                tech,
                Object.fromEntries([
                  ...data.routes.map((t) => [t.id, t.id + " · " + t.name]),
                  ...(pair ? [["", "全部路线"]] : []),
                ]),
                (v) => {
                  selectTech(v);
                  if (!rank) choose([]);
                },
              )}
              {options.length > 1 &&
                select(
                  "配对",
                  pairIndex,
                  Object.fromEntries(
                    options.map((p, i) => [String(i), p.b + " − " + p.a]),
                  ),
                  setPair,
                )}
              {select(
                "数据来源",
                origin,
                {
                  "": "全部来源",
                  A1: "A1 当地直接",
                  A2: "A2 规格代理",
                  B1: "B1 地区代理",
                  C: "C 论文迁移",
                  ...(data.name.includes(" · 情景 ") ? { 固定价: "用户固定价" } : {}),
                },
                setOrigin,
              )}
              <label>
                <input
                  type="checkbox"
                  checked={warnings}
                  onChange={(e) => onlyWarnings(e.target.checked)}
                />
                仅异常报价
              </label>
              {select(
                "实验",
                exp,
                Object.fromEntries(
                  Object.entries(experiments).map(([k, v]) => [k, k + " " + v]),
                ),
                setExp,
              )}
              {select(
                "直接覆盖",
                min,
                {
                  "0": "不限",
                  "20": "≥ 20%",
                  "30": "≥ 30%",
                  "40": "≥ 40%",
                  "50": "≥ 50%",
                },
                coverage,
              )}
              <input
                aria-label="搜索地区"
                placeholder="搜索地区或代码"
                value={query}
                onChange={(e) => search(e.target.value)}
              />
              <button
                onClick={() => {
                  area("");
                  setStatus(initial);
                  setOrigin("");
                  onlyWarnings(false);
                  choose([]);
                  setPair("0");
                  selectTech(first);
                  setExp("E4");
                  coverage("0");
                  search("");
                  setLimit("10");
                  setSort("p50");
                  setMetric("p50");
                }}
              >
                重置
              </button>
            </div>
          )}
          {tab === 0 && (
            <>
              <div className="b-kpis">
                <article>
                  <span>当前地区</span>
                  <strong>
                    {locations.length} <small>/ {data.regions.length}</small>
                  </strong>
                  <small>
                    {data.source === "regional"
                      ? (data.regions.length < 82
                          ? "部分地区 · "
                          : "全地区 · ") +
                        data.routes.length +
                        " 条路线"
                      : Object.entries(group)
                          .map(
                            ([key, name]) =>
                              name +
                              " " +
                              data.regions.filter((r) => r.status === key)
                                .length,
                          )
                          .join(" · ")}
                  </small>
                </article>
                <article>
                  <span>{rank ? "最低 P50" : "可查看情景"}</span>
                  <strong>
                    {rank ? (minRow ? num(minRow.s.p50, 2) : "—") : rows.length}
                  </strong>
                  <small>{rank ? minRow?.name : "不提供排名"}</small>
                </article>
                <article>
                  <span>{pair ? pairLabel + "超过 50%" : "报价需核查"}</span>
                  <strong>
                    {pair
                      ? locations.filter((r) => compare(r, exp) > 0.5).length
                      : rows.filter((p) => p.x.params.some((m) => m.warning))
                          .length}{" "}
                    <small>/ {locations.length} 地区</small>
                  </strong>
                  <small>
                    {pair ? "同地区配对" : "与论文迁移价相差超过 5 倍"}
                  </small>
                </article>
                <article>
                  <span>平均当地直接覆盖率</span>
                  <strong>
                    {covered.length
                      ? pct(
                          covered.reduce((a, p) => a + p.x.coverage.local, 0) /
                            covered.length,
                        )
                      : "—"}
                  </strong>
                  <small>按 E0 已建模成本计算，路线等权</small>
                </article>
              </div>
            </>
          )}
          {tab !== 6 && (
            <div className="b-note">
              {data.notes.join(" ")} {data.gaps.length > 0 && "原始证据缺口共 "}
              {data.gaps.length} 项记录。{" "}
              <button onClick={() => go(4)}>查看依据 ↗</button>
            </div>
          )}
          {tab === 1 && visible.length > 0 && (
            <>
              <section>
                <div className="b-head">
                  <h2>
                    {chosen.length
                      ? "跨筛选对比清单"
                      : pair
                        ? "最低 P50 地区的路线"
                        : "当前筛选样例"}
                  </h2>
                  <button onClick={() => choose([])}>清空选择</button>
                  <button onClick={() => csv(visible, exp, data, pairLabel)}>
                    导出对比 CSV
                  </button>
                </div>
                <p>
                  在情景明细勾选最多 8
                  组。清单保留跨组选择，实验同步切换。跨地区不计算胜率。
                </p>
                {table(visible)}
                <details>
                  <summary>对比基准价格、资本及固定费用</summary>
                  <div className="b-scroll">
                    <table>
                      <thead>
                        <tr>
                          <th>经济参数</th>
                          {visible.map((p) => (
                            <th key={p.id}>{p.name}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {[
                          ...new Set(
                            visible.flatMap((p) =>
                              p.x.params.map((m) => m.key),
                            ),
                          ),
                        ].map((k) => (
                          <tr key={k}>
                            <td>
                              {k === "fixed_capital"
                                ? "固定资本"
                                : data.labels[k]}
                            </td>
                            {visible.map((p) => {
                              const m = p.x.params.find((v) => v.key === k);
                              return (
                                <td key={p.id}>
                                  {m
                                    ? num(m.value, m.value < 1 ? 6 : 2) +
                                      " " +
                                      m.unit +
                                      " · " +
                                      m.match
                                    : "—"}
                                </td>
                              );
                            })}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </details>
              </section>
              <div className="b-grid">
                <section>
                  <h2>LCOP 分布</h2>
                  <Distribution rows={visible} exp={exp} unit={data.unit} />
                </section>
                {pair ? (
                  <section>
                    <h2>
                      同地区成本差 {pair.b} − {pair.a}
                    </h2>
                    <Distribution
                      rows={visible}
                      exp={exp}
                      diff
                      unit={data.unit}
                      note={"正值表示 " + pair.a + " 较低"}
                    />
                  </section>
                ) : (
                  <section>
                    <h2>适用范围</h2>
                    <p>
                      {data.routes.length === 1
                        ? "单路线仅支持地区分布对比。"
                        : "证据或边界不足，不计算路线胜率。"}
                    </p>
                    {data.notes.map((n) => (
                      <p key={n}>{n}</p>
                    ))}
                  </section>
                )}
              </div>
              <div className="b-grid">
                <section>
                  <h2>成本构成 · E0</h2>
                  <Stack
                    rows={visible}
                    kind="cost"
                    data={data}
                    percent={false}
                  />
                </section>
                <section>
                  <h2>方差来源 · E4</h2>
                  <Stack rows={visible} kind="shares" data={data} />
                </section>
              </div>
            </>
          )}
          {tab === 6 ? (
            <section>
              <div className="b-head">
                <h2>{l("研究报告与全量数据", "Reports and complete data")}</h2>
                <button className="lcop-primary" disabled={!rows.length} onClick={() => csv(rows, exp, data, pairLabel)}>
                  ↓ {l("导出筛选结果", "Export filtered results")} · {rows.length}
                </button>
              </div>
              <p>
                {data.paper} {data.year} 年 · {data.regions.length} 个地区 ·
                种子 {data.seed} · {data.run}
              </p>
              {data.status && data.status !== "ready" && (
                <p>分析可用，附加导出尚未完成。</p>
              )}
              <div className="b-files">
                {Object.entries(exportsList)
                  .filter(([key]) =>
                    offline ? attachments[key] : data.files?.[key],
                  )
                  .map(([key, v]) => (
                    <a
                      key={key}
                      href={
                        offline
                          ? attachments[key]
                          : api + "/" + data.analysis_id + "/files/" + key
                      }
                      download={
                        offline
                          ? data.paper +
                            "-" +
                            data.year +
                            "-" +
                            key +
                            (["report", "methodology"].includes(key)
                              ? ".md"
                              : ".xlsx")
                          : undefined
                      }
                    >
                      {v} ↓
                    </a>
                  ))}
              </div>
              <h3>范围与方法</h3>
              {data.notes.map((n) => (
                <p key={n}>{n}</p>
              ))}
              {data.routes.map((t) => (
                <p key={t.id}>
                  {t.id} · {t.name} · {t.product} · 年产 {num(t.annual_t)} t。
                  {t.boundary}
                </p>
              ))}
            </section>
          ) : status === "missing" ? (
            <section>
              <h2>无法量化的地区</h2>
              {regions
                .filter((r) => !r.rows.length)
                .map((r) => (
                  <p key={r.id}>
                    {r.name} {r.id} {r.reason}
                  </p>
                ))}
              {!regions.some((r) => !r.rows.length) && (
                <p>当前范围无缺失地区。</p>
              )}
            </section>
          ) : !rows.length ? (
            <section>没有符合筛选条件的结果。请调整筛选条件。</section>
          ) : (
            <>
              {tab === 0 && main()}
              {tab === 2 && (
                <section>
                  <div className="b-head">
                    <h2>成本构成 · E0</h2>
                    <button onClick={() => setRelative(!relative)}>
                      {relative ? "切换到 " + data.unit : "切换到百分比"}
                    </button>
                  </div>
                  <p>
                    折现成本按抵扣前正成本计算比例，副产抵扣为负。当前展示{" "}
                    {rows.length} 组。
                  </p>
                  <Stack
                    rows={rows}
                    kind="cost"
                    percent={relative}
                    data={data}
                  />
                </section>
              )}
              {tab === 3 && (
                <>
                  <section>
                    <h2>成本与风险 / {exp}</h2>
                    <small>横轴为 P50，纵轴为 CV。颜色区分路线。</small>
                    <Risk
                      rows={rows}
                      pick={(name) =>
                        open(rows.find((p) => p.name === name)!.id)
                      }
                    />
                  </section>
                  <div className="b-grid">
                    <section>
                      <h2>来源贡献 · E4</h2>
                      <Stack rows={rows} kind="shares" data={data} />
                    </section>
                    <section>
                      <h2>参数贡献 · E4</h2>
                      <Stack rows={rows} kind="drivers" data={data} />
                    </section>
                  </div>
                </>
              )}
              {tab === 4 && (
                <>
                  <section>
                    <h2>已建模成本来源 · E0</h2>
                    <p>
                      按已建模正成本加权，副产抵扣与未量化缺口不计入分母。A1
                      当地匹配，A2 规格或档位代理，B1 地区代理，C 论文迁移。
                    </p>
                    <Stack rows={rows} kind="coverage" data={data} />
                  </section>
                  <section>
                    <h2>未量化费用</h2>
                    {data.gaps.map((g, i) => (
                      <details key={i}>
                        <summary>
                          {typeof g === "string"
                            ? "缺口 " + (i + 1)
                            : g.route + " " + g.category}
                        </summary>
                        {typeof g === "string" ? g : g.basis}
                      </details>
                    ))}
                  </section>
                </>
              )}
              {[0, 1, 5].includes(tab) && (
                <section>
                  <div className="b-head">
                    <h2>情景明细 {rows.length} 组</h2>
                    <button onClick={() => go(1)}>
                      对比已选 {selected.length} 组 →
                    </button>
                  </div>
                  {table(rows)}
                </section>
              )}
            </>
          )}
          <footer>
            Tea Audit Agent / {data.paper} ·
            当前仅完成部分地区化，技术消耗固定，结果待复核。
          </footer>
        </div>
      </div>
      {picked && (
        <div className="b-shade" onClick={() => open("")}>
          <aside
            role="dialog"
            aria-label="参数溯源"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="b-head">
              <h2>{picked.name}</h2>
              <button onClick={() => open("")}>关闭 ×</button>
            </div>
            <p>
              {picked.r.id} {group[picked.x.status]} {picked.r.reason}
            </p>
            <h3>
              {exp} P50 {num(picked.s.p50, 2)} {data.unit}
            </h3>
            <p>
              P5–P95 {num(picked.s.p05, 2)} – {num(picked.s.p95, 2)}{" "}
              {pair && pairLabel + " " + pct(compare(picked.r, exp), 2)}
            </p>
            <label>{check(picked)} 加入对比</label>
            {picked.r.winners && picked.r.winners[exp] && (
              <p>
                最低成本概率（并列均分）{" "}
                {Object.entries(picked.r.winners[exp])
                  .map(([k, v]) => k + " " + pct(v))
                  .join(" / ")}
              </p>
            )}
            <p>
              {picked.x.attribution.method} {picked.x.attribution.reason}{" "}
              {picked.x.attribution.standard_errors &&
                "最大标准误 " +
                  pct(
                    Math.max(
                      ...Object.values(
                        picked.x.attribution.standard_errors,
                      ).flatMap(Object.values),
                    ),
                    2,
                  )}
            </p>
            <h3>参数溯源</h3>
            {picked.x.params.map((m) => (
              <details key={m.key} open={!!m.warning}>
                <summary>
                  {data.labels[m.key]} {m.match}{" "}
                  {num(m.value, m.value < 1 ? 6 : 2)} {m.unit}
                </summary>
                <p>
                  论文原值 {num(m.original, 4)} {m.original_unit || m.unit} /
                  来源 {m.origin}
                </p>
                <p>{m.reason}</p>
                <p>{m.paper_reason}</p>
                {m.db_reason && <p>库内依据 {m.db_reason}</p>}
                {m.proxy && (
                  <div className="b-provenance">
                    <b>
                      {data.year} 年 ·{" "}
                      {
                        {
                          band: "当地档位修正",
                          donor: "单地区代理",
                          median: "候选池中位价",
                          paper: "论文迁移",
                        }[m.proxy.method]
                      }
                    </b>
                    {m.proxy.advice && (
                      <p>
                        API 建议（{m.proxy.advice.review}）
                        {m.proxy.advice.model}，G{m.proxy.advice.G} S
                        {m.proxy.advice.S}
                        <br />
                        {m.proxy.advice.reason}
                      </p>
                    )}
                    {m.proxy.source_ids && (
                      <p>
                        价格记录 {m.proxy.source_ids.join(" / ")}
                        <br />
                        换汇后乘数 {num(m.proxy.factor ?? 1, 6)}
                      </p>
                    )}
                    {m.proxy.calibration &&
                      m.proxy.calibration.status !== "constant" && (
                        <p>
                          {m.proxy.method === "donor"
                            ? "池内地区对离散度，未验证指定地区对"
                            : "同年留一验证"}
                          n = {m.proxy.calibration.n}
                          <br />
                          绝对百分比误差中位数 {pct(m.proxy.calibration.mdape)}
                          ，对数 RMSE {num(m.proxy.calibration.rmse_log, 4)}
                        </p>
                      )}
                  </div>
                )}
                <p>
                  {m.source} {m.sheet} {m.cell} {m.variant}
                </p>
                {m.audit && (
                  <p>
                    原币 {num(m.audit.original, 6)} {m.audit.source_unit}{" "}
                    美元换算系数 {num(m.audit.fx_factor, 6)}
                  </p>
                )}
                <p>
                  E4 样本 P5–P95 {num(m.sample.p05, 5)} – {num(m.sample.p95, 5)}
                </p>
                <p>
                  基础评分{" "}
                  {Object.entries(m.db_scores || m.paper_scores || {})
                    .map(([k, v]) => k + (v ?? "?"))
                    .join(" ")}{" "}
                  附加目标{" "}
                  {Object.entries(m.scores || {})
                    .map(([k, v]) => k + v)
                    .join(" ") || "无"}
                </p>
                {m.parts.map((v) => (
                  <p key={v.id}>
                    {v.axis} σ = {num(v.sigma, 4)} {v.id}
                  </p>
                ))}
              </details>
            ))}
            <h3>与论文基准的成本变化 · E0</h3>
            <Waterfall p={picked} data={data} />
            {Object.entries(picked.x.waterfall.changes ?? {}).map(([k, v]) => (
              <p key={k}>
                {data.labels[k] || k} {num(v, 2)} {data.unit}
              </p>
            ))}
          </aside>
        </div>
      )}
    </>
  );
}
