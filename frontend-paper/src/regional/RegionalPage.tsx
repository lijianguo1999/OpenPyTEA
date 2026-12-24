import { useState, useEffect, useRef } from "react";
import { tr, useLocale } from "../i18n";
import "./regional.css";

export type Catalog = { papers: string[]; regions: Record<string, string> };
type Item = {
  key: string;
  kind: string;
  commodity?: string;
  economic_type?: string;
  migration_method?: string;
  evidence?: { status: string; paths: string[] };
  matrix: string;
  reason: string;
  unit: string;
  value: number;
  scores: Record<string, number>;
};
export type Route = {
  id: string;
  name: string;
  product: string;
  base: number;
  currency: string;
  year: number;
  reported_year?: number | null;
  year_info?: { base: { is_proxy: boolean } };
  annual_t: number;
  power_mwh: number;
  band: string;
  boundary: string;
  items: Item[];
};
type Profile = {
  paper: string;
  name: string;
  assessment: string;
  ready: boolean;
  grade?: string;
  mode?: string;
  notes?: string[];
  comparable?: boolean;
  errors: string[];
  gaps: unknown[];
  routes: Route[];
};
export type Stat = {
  mean: number;
  p05: number;
  p50: number;
  p95: number;
  std: number;
};
type Mapping = {
  key: string;
  value: number;
  category: string;
  commodity?: string;
  warning?: string;
  unit: string;
  match: string;
  reason: string;
  correlation: number | null;
  variant?: string;
  audit?: { price_id: string };
};
export type Row = {
  id: string;
  stats: Record<string, Stat>;
  mapping: Mapping[];
  costs: { capital: number; operation: number; credit: number };
};
export type Region = {
  id: string;
  name: string;
  routes: Row[];
  pairs?: {
    a: string;
    b: string;
    lower: number;
    tie: number;
    difference: Stat;
  }[];
  cheapest?: Record<string, number>;
};
export type Result = {
  run: string;
  year: number;
  samples: number;
  seed: number;
  regions: Region[];
  profile: Profile;
};
export type Preview = { profile: Profile; result: Result | null };
type SummaryItem = { kind?: string; text: string; evidence?: string[] };
type RegionalSummary = {
  headline: string;
  key_findings?: SummaryItem[];
  anomalies?: SummaryItem[];
  cautions?: string[];
  model_note?: string;
};
const api = "/api/regional-tea";
const query = new URLSearchParams(location.search);

const fmt = (n: number) =>
  n.toLocaleString("zh-CN", { maximumFractionDigits: 2 });
const pct = (n: number) => fmt(n * 100) + "%";
const price = (n: number) =>
  n >= 1 ? fmt(n) : Number(n.toPrecision(5)).toString();
const labels: Record<string, string> = {
  E0: "确定值",
  E1: "库价",
  E2: "论文",
  E3: "迁移与代理",
  E4: "综合",
};
const names: Record<string, string> = {
  H2_kg: "外购氢气",
  CO2_kg: "外购 CO₂",
  carbon_dioxide_kg: "CO₂",
  liquid_oxygen_kg: "液氧销售抵扣",
  EG_kg: "乙二醇销售抵扣",
  EC_kg: "碳酸乙烯酯销售抵扣",
  electrolysis_kWh: "电解用电",
  capture_power_kWh: "捕集用电",
  methanol_kg: "甲醇",
  ethylene_oxide_kg: "环氧乙烷",
  wind_electricity_kWh: "风电",
  steam_kWhth: "蒸汽热量",
  cooling_water_m3: "冷却水",
  labor_EUR: "人工费用",
  misc_balance_EUR: "杂项差额",
  unallocated_variable_EUR: "未分配变动费用",
  unsplit_variable_cost_operating_day: "每运行日未拆分费用",
  wheat_straw_dry_kg: "干麦秸",
  wastewater_disposal_kg: "废水处置",
  H2_cost_year: "氢气年费",
  CO2_cost_year: "CO₂ 年费",
  utilities_cost_year: "公用工程年费",
  unallocated_cost_year: "未拆分年费",
  electrolysis_electricity_kWh: "最低电解电耗",
  fixed_capital: "固定资本",
  fixed_opex: "年度固定费用",
  unallocated_VCP_EUR: "未分配变动费用",
  oxygen_kg: "氧气销售抵扣",
  captured_CO2_kg: "外购捕集 CO₂",
  co2_kg: "CO₂",
  electricity_kWh: "工业电力",
  HP_steam_kg: "高压蒸汽",
  MP_steam_kg: "中压蒸汽",
  cooling_water_kg: "冷却水",
  process_water_kg: "工艺水",
  ruthenium_based_catalyst_kg: "钌基催化剂",
  phosphino_based_catalyst_kg: "膦基催化剂",
  activated_charcoal_norit_kg: "活性炭",
  deionized_water_m3: "去离子水",
};
async function get<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(api + path, options);
  if (!res.ok) {
    const detail = (await res.json().catch(() => ({}))).detail;
    throw new Error(
      typeof detail === "string" ? detail : "请求失败，请检查输入和后端服务",
    );
  }
  return res.json();
}
function Scope({ profile: p }: { profile: Profile }) {
  return (
    <section className="rt-scope">
      <div className="rt-top">
        <span className={p.grade === "A" ? "rt-tag" : "rt-tag warn"}>
          {!p.ready
            ? "需复核"
            : p.grade === "A"
              ? "A · 主要费用已核对"
              : p.grade === "B"
                ? "B · 条件估算"
                : "C · 已建模成本"}
        </span>
        <span>
          {p.routes.length} 条路线 · {p.gaps.length} 项原始缺口
        </span>
      </div>
      <h1>{p.name}</h1>
      <p className="rt-note">
        上方 A/B/C 表示论文经济证据与模型核对等级。地区报价覆盖和路线可比性分别检查，证据等级本身不代表地区价格覆盖充分。
      </p>
      {p.comparable === false && (
        <p className="rt-warning">
          当前路线边界或经济数据覆盖尚未确认可比。系统会展示各路线估算，但不提供路线排名、配对差值或胜率解释。
        </p>
      )}
      {!!p.notes?.length && (
        <div className="rt-warning">
          {p.notes.map((n) => (
            <div key={n}>{n}</div>
          ))}
        </div>
      )}
      {!p.ready && (
        <div className="rt-warning">
          <strong>以下问题影响地区换算，已暂停试算</strong>
          <ul>
            {p.errors.slice(0, 6).map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
          {p.errors.length > 6 && (
            <details>
              <summary>其余 {p.errors.length - 6} 项</summary>
              {p.errors.slice(6).map((e) => (
                <p key={e}>{e}</p>
              ))}
            </details>
          )}
        </div>
      )}
      {p.gaps.length > 0 && (
        <details>
          <summary>查看 {p.gaps.length} 项原始证据缺口</summary>
          <ul>
            {p.gaps.map((v, i) => (
              <li key={i}>{typeof v === "string" ? v : JSON.stringify(v)}</li>
            ))}
          </ul>
        </details>
      )}
      {p.routes.map((r) => (
        <details key={r.id}>
          <summary>
            <b>{r.id}</b> {r.name} ·{" "}
            {!r.year ? "基年缺失" : r.year + (r.year_info?.base.is_proxy ? " 年代理基准" : " 年基准")}{" "}
            {fmt(r.base)} {r.currency}/
            {/_(kg|t)$/.test(r.product) ? "t" : "千单位"} · 查看适配
          </summary>
          <p>{r.boundary}</p>
          <p>
            {r.product} · 年产 {fmt(r.annual_t)} t ·{" "}
            {r.power_mwh > 0
              ? "已建模年购电 " +
                fmt(r.power_mwh) +
                " MWh · 欧洲 " +
                r.band +
                " 档"
              : "未单列通用工业购电"}
          </p>
          <div className="rt-scroll">
            <table>
              <thead>
                <tr>
                  <th>原始参数</th>
                  <th>数值</th>
                  <th>系谱</th>
                  <th>评分依据</th>
                </tr>
              </thead>
              <tbody>
                {r.items.map((v) => (
                  <tr key={v.key}>
                    <td>
                      {v.key}
                      <br />
                      <small>{v.commodity || v.economic_type || v.kind}</small>
                      {v.evidence && (
                        <details>
                          <summary>
                            {{
                              numeric: "有数值系谱",
                              text: "文字依据",
                              partial: "部分数值",
                              project_only: "仅项目记录",
                            }[v.evidence.status] || "系谱"}
                          </summary>
                          {v.evidence.paths.join(" · ")}
                        </details>
                      )}
                    </td>
                    <td>
                      {price(v.value)} {v.unit}
                    </td>
                    <td>
                      {v.matrix}
                      <br />
                      {Object.entries(v.scores)
                        .map(([a, n]) => a + n)
                        .join(" ")}
                    </td>
                    <td>{v.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      ))}
      <small>
        {p.assessment}。{p.gaps.length > 0 ? "未量化费用未额外补入。" : ""}
      </small>
    </section>
  );
}
function Results({ data: d }: { data: Result }) {
  const { locale } = useLocale();
  const l = (zh: string, en: string) => tr(locale, zh, en);
  const [summary, setSummary] = useState<RegionalSummary>();
  const [summaryBusy, setSummaryBusy] = useState(false);
  const [summaryError, setSummaryError] = useState("");
  const summaryRequest = useRef("");
  const [selected, select] = useState(0);
  const [exp, setExp] = useState("E4");
  const [area, setArea] = useState("");
  const [routeId, setRouteId] = useState("");
  const [sort, setSort] = useState(false);
  const rows = d.regions
    .filter((r) => r.id.startsWith(area))
    .flatMap((region) =>
      region.routes.map((row, i) => ({ region, row, i, s: row.stats[exp] })),
    )
    .filter((r) => !routeId || r.row.id === routeId);
  if (sort) rows.sort((a, b) => a.s.p50 - b.s.p50);
  const { region, row, i } = rows[selected] ?? rows[0];
  const max = Math.max(1, ...rows.map((r) => r.s.p95)) * 1.06;
  const base = d.profile.routes[i];
  const currentInputs = row?.mapping.filter((item) => item.category === "input") ?? [];
  const currentRegionalQuotes = currentInputs.filter((item) => item.audit?.price_id).length;
  const noRegionalDifferences = d.regions.length > 1 && d.profile.routes.every((route) => {
    const means = d.regions
      .map((area) => area.routes.find((candidate) => candidate.id === route.id)?.stats.E4?.mean)
      .filter((value): value is number => typeof value === "number");
    return means.length === d.regions.length && means.every((value) =>
      Math.abs(value - means[0]) <= 1e-9 * Math.max(1, Math.abs(means[0])),
    );
  });
  const files = {
    "report.md": "报告",
    "summary.csv": "汇总 CSV",
    "scenario_profile.json": "适配文件",
    ...(d.profile.grade ? { "economic_profile.json": "经济参数" } : {}),
    "results.json": "结果 JSON",
  };
  async function generateSummary() {
    setSummaryBusy(true);
    setSummaryError("");
    try {
      const value = await get<RegionalSummary>(
        `/analyses/${encodeURIComponent(d.run)}/summary?language=${locale}`,
        { method: "POST" },
      );
      setSummary(value);
    } catch (e) {
      setSummaryError(e instanceof Error ? e.message : String(e));
    } finally {
      setSummaryBusy(false);
    }
  }
  useEffect(() => {
    const requestKey = `${d.run}:${locale}`;
    if (summaryRequest.current === requestKey) return;
    summaryRequest.current = requestKey;
    // Generate the summary as soon as a completed result is loaded. The API
    // itself falls back to the deterministic summary when model access fails.
    void generateSummary();
    // A new run is the only event that should trigger another request.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [d.run, locale]);
  return (
    <>
      <section>
        <div className="rt-top">
          <h2>{d.year} 年地区 LCOP</h2>
          <a
            className="rt-analysis"
            href={
              "?" +
              new URLSearchParams({
                analysis: d.profile.paper,
                year: String(d.year),
                run: d.run,
              })
            }
          >
            打开本次结果分析 ↗
          </a>
          <div className="rt-files">
            {Object.entries(files).map(([kind, title]) => (
              <a
                key={kind}
                href={
                  api +
                  "/file?" +
                  new URLSearchParams({
                    paper: d.profile.paper,
                    year: String(d.year),
                    run_id: d.run,
                    kind,
                  })
                }
              >
                {title} ↓
              </a>
            ))}
          </div>
        </div>
        <small>
          {d.regions.length} 个地区 · {fmt(d.samples)} 次抽样 · 种子 {d.seed} ·
          税前 USD/t 主产品
        </small>
        <p className="rt-note">
          论文证据等级为 {d.profile.grade || "未评级"}，路线可比性
          {d.profile.comparable === false ? "尚未确认" : "已通过当前规则检查"}。当前选中
          {region?.name} · {row?.id} 有 {currentRegionalQuotes}/{currentInputs.length} 项投入实际采用了兼容地区报价。
        </p>
        <section className="rt-summary">
          <div className="rt-summary-head">
            <div>
              <h3>{l("结果总结", "Result summary")}</h3>
              <small>{l("程序计算事实优先，API 生成的解释仅供参考。", "Calculated facts are primary. API-generated explanations are advisory.")}</small>
            </div>
            <span className="rt-summary-status" role="status">
              {summaryBusy ? l("正在生成…", "Generating…") : summary ? l("已自动生成", "Generated automatically") : l("等待结果", "Waiting for result")}
            </span>
          </div>
          {summaryError && <p role="alert">{summaryError}</p>}
          {summary && (
            <>
              <strong>{summary.headline}</strong>
              {!!summary.key_findings?.length && <><h4>{l("关键结论", "Key findings")}</h4><ul>{summary.key_findings.map((item, i) => <li key={i}>{item.text}</li>)}</ul></>}
              {!!summary.anomalies?.length && <div className="rt-warning"><h4>{l("建议复核", "Review recommended")}</h4><ul>{summary.anomalies.map((item, i) => <li key={i}>{item.text}</li>)}</ul></div>}
              {!!summary.cautions?.length && <><h4>{l("注意事项", "Cautions")}</h4><ul>{summary.cautions.map((item, i) => <li key={i}>{item}</li>)}</ul></>}
              {summary.model_note && <small>{summary.model_note}</small>}
            </>
          )}
        </section>
        {noRegionalDifferences && (
          <p className="rt-warning">
            所有路线在所选地区的 E4 结果相同，当前模型输入没有产生地区间成本差异。该结果不能用于地区选址比较。
          </p>
        )}
        {rows.some((r) => r.row.mapping.some((v) => v.warning)) && (
          <p className="rt-warning">
            ⚠ 部分当地报价与论文迁移价相差超过 5
            倍。已保留原值，使用前请检查标记行的价格来源。
          </p>
        )}
        <div className="rt-tabs">
          {Object.entries(labels).map(([k, v]) => (
            <button
              key={k}
              aria-pressed={exp === k}
              onClick={() => {
                setExp(k);
                select(0);
              }}
            >
              {k} {v}
            </button>
          ))}
        </div>
        <div className="rt-tools">
          <select
            aria-label="结果地区"
            value={area}
            onChange={(e) => {
              setArea(e.target.value);
              select(0);
            }}
          >
            <option value="">全部地区</option>
            {["CN-", "EU-"].map(
              (k) =>
                d.regions.some((r) => r.id.startsWith(k)) && (
                  <option key={k} value={k}>
                    {k === "CN-" ? "中国" : "欧洲"}
                  </option>
                ),
            )}
            {d.regions.map((v) => (
              <option key={v.id} value={v.id}>
                {v.name}
              </option>
            ))}
          </select>
          {d.profile.routes.length > 1 && (
            <select
              aria-label="结果路线"
              value={routeId}
              onChange={(e) => {
                setRouteId(e.target.value);
                select(0);
              }}
            >
              <option value="">全部路线</option>
              {d.profile.routes.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.id} · {v.name}
                </option>
              ))}
            </select>
          )}
          {d.profile.comparable !== false && (
            <button
              aria-pressed={sort}
              onClick={() => {
                setSort(!sort);
                select(0);
              }}
            >
              {sort
                ? "恢复地区顺序"
                : exp === "E0"
                  ? "按确定值升序"
                  : "按 P50 升序"}
            </button>
          )}
          <small>{rows.length} 行</small>
        </div>
        <div className="rt-plot" key={area + routeId + sort + exp}>
          <div className="rt-line rt-key">
            <span>地区 / 路线</span>
            <span>
              0<span style={{ float: "right" }}>{fmt(Math.ceil(max))}</span>
            </span>
            <span>{exp === "E0" ? "确定值" : "P50"}</span>
            <span>{exp === "E0" ? "" : "P05 – P95"}</span>
          </div>
          {rows.map(({ region: r, row: v, i: j, s }, idx) => (
            <button
              key={r.id + v.id}
              aria-pressed={idx === selected}
              className={"rt-line " + (j % 2 ? "alt" : "")}
              onClick={() => select(idx)}
            >
              <span>
                {v.mapping.some((m) => m.warning) ? "⚠ " : ""}
                {r.name} {r.routes.length > 1 && <small>{v.id}</small>}
              </span>
              <span className="rt-track">
                <i
                  style={{
                    left: pct(s.p05 / max),
                    width: pct((s.p95 - s.p05) / max),
                  }}
                />
                <b style={{ left: pct(s.p50 / max) }} />
              </span>
              <strong>{fmt(s.p50)}</strong>
              <span>
                {exp === "E0" ? "—" : fmt(s.p05) + " – " + fmt(s.p95)}
              </span>
            </button>
          ))}
        </div>
        <small>
          点击地区行查看明细。圆点为
          {exp === "E0" ? "确定值" : "中位数，线段为 90% 模拟区间"}
          。同一年内比较，区间重叠时请谨慎解读。
        </small>
      </section>
      {region.pairs && (
        <section>
          <h2>{region.name} · E4 路线比较</h2>
          <p>
            最低成本概率
            {Object.entries(region.cheapest!).map(([key, n]) => (
              <strong key={key}>
                {key} {pct(n)}
              </strong>
            ))}
            <small>平局均分</small>
          </p>
          {region.pairs.map((p) => (
            <p key={p.a + p.b}>
              {p.a} 成本更低的概率为 {pct(p.lower)}，平局 {pct(p.tie)}。{p.b} 减{" "}
              {p.a} 的中位差为 {fmt(p.difference.p50)} USD/t。
            </p>
          ))}
        </section>
      )}
      <section>
        <h2>
          {region.name} · {row.id} 成本与来源
        </h2>
        <div className="rt-costs">
          {[
            ["E0 资本", row.costs.capital],
            ["E0 运营", row.costs.operation],
            ["E0 副产抵扣", row.costs.credit],
            ["E4 标准差", row.stats.E4.std],
          ].map(([k, n]) => (
            <div key={k}>
              {k}
              <strong>{fmt(Number(n))}</strong>
            </div>
          ))}
        </div>
        <small>
          单位为 USD/t。A1 当地匹配，A2 规格或档位代理，B1 地区代理，C
          论文迁移。相关系数反映参数与 E4 成本的线性关联。
        </small>
        <div className="rt-scroll">
          <table>
            <thead>
              <tr>
                <th>经济参数</th>
                <th>情景值</th>
                <th>来源</th>
                <th>相关系数</th>
                <th>采用依据</th>
              </tr>
            </thead>
            <tbody>
              {row.mapping.map((v) => (
                <tr key={v.key}>
                  <td>{names[v.key] || v.key}</td>
                  <td>
                    {price(v.value)} <small>{v.unit}</small>
                  </td>
                  <td>
                    <b>{v.match}</b>
                  </td>
                  <td>{v.correlation?.toFixed(3) ?? "—"}</td>
                  <td>
                    {v.reason}
                    {v.variant && <small> · {v.variant}</small>}
                    <details>
                      <summary>溯源</summary>
                      {v.audit?.price_id ||
                        base.items.find((it) => it.key === v.key)?.reason}
                    </details>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="rt-note">
          中国工业电价假设为两部制 110 kV，欧洲按稳态用电量选档。建厂地区系数取
          1。未匹配的运营费用按美国 CPI-U
          近似迁移，技术性能固定。代理与系谱评分仍需复核。
        </p>
      </section>
    </>
  );
}
export default function RegionalPage() {
  const { locale } = useLocale();
  const l = (zh: string, en: string) => tr(locale, zh, en);
  const [catalog, setCatalog] = useState<Catalog>();
  const [paper, setPaper] = useState(query.get("regional") || "D09");
  const [year, setYear] = useState(Number(query.get("year")) || 2024);
  const [samples, setSamples] = useState(2000);
  const [regions, setRegions] = useState<string[]>([]);
  const [preview, setPreview] = useState<Preview>();
  const [error, setError] = useState("");
  const [task, setTask] = useState<{ message: string; done: number }>();
  const [full, setFull] = useState(query.get("full") === "true");
  const url =
    "/preview?" +
    new URLSearchParams({ paper, year: String(year), full: String(full) });
  useEffect(() => {
    get<Catalog>("")
      .then((c) => {
        setCatalog(c);
        setRegions(Object.keys(c.regions));
      })
      .catch((e) => setError(e.message));
  }, []);
  useEffect(() => {
    let active = true;
    history.replaceState(
      null,
      "",
      "?" +
        new URLSearchParams({
          regional: paper,
          year: String(year),
          ...(full ? { full: String(full) } : {}),
        }),
    );
    get<Preview>(url)
      .then((p) => {
        if (active) setPreview(p);
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, [paper, year, url, full]);
  function clear() {
    setFull(false);
    setPreview(undefined);
    setError("");
  }
  async function start() {
    setError("");
    setTask({ message: "提交试算", done: 0 });
    try {
      const job = await get<{ id: string }>("/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ paper, year, regions, samples }),
      });
      for (;;) {
        await new Promise((resolve) => setTimeout(resolve, 600));
        const v = await get<{
          status: string;
          message: string;
          done: number;
          warning?: string;
          analysis_id?: string;
        }>("/jobs/" + job.id);
        if (v.status === "failed") throw new Error(v.message);
        setTask(v);
        if (v.status === "complete") {
          if (v.warning) setError(v.warning);
          setFull(false);
          setPreview(
            await get<Preview>(url.replace("full=true", "full=false")),
          );
          break;
        }
      }
    } catch (e) {
      const message = (e as Error).message;
      // Job state is kept in memory. If the API process restarted while a
      // calculation was running, recover the latest persisted result instead
      // of leaving the page stuck on a 404 polling error.
      if (message.includes("任务不存在或服务已重启")) {
        try {
          const recovered = await get<Preview>(
            "/preview?" +
              new URLSearchParams({ paper, year: String(year), full: "false" }),
          );
          if (recovered.result) {
            setFull(false);
            setPreview(recovered);
            setError("任务状态已丢失，已恢复最近一次已保存结果。");
            return;
          }
        } catch {
          // Preserve the original polling error when no saved result exists.
        }
      }
      setError(message);
    } finally {
      setTask(undefined);
    }
  }
  return (
    <div className="regional">
      <header>
        <div className="rt-breadcrumb">
          <a href="./">{l("项目", "Project")}</a>
          <span aria-hidden="true">›</span>
          <a href="?paperAnalysis=1">{l("论文分析", "Paper analysis")}</a>
          <span aria-hidden="true">›</span>
          <strong>{l("单年度试算", "Single-year run")}</strong>
          <a
            className="rt-analysis"
            href={
              "?" + new URLSearchParams({ analysis: paper, year: String(year) })
            }
          >
            {l("查看 LCOP 结果 ↗", "View LCOP results ↗")}
          </a>
        </div>
      </header>
      <main>
        <aside>
          <section>
            <h2>{l("情景配置", "Scenario setup")}</h2>
            <fieldset disabled={!!task}>
              <label>
                {l("论文数据包", "Paper case")}
                <select
                  value={paper}
                  onChange={(e) => {
                    clear();
                    setPaper(e.target.value);
                  }}
                >
                  {catalog?.papers.map((k) => (
                    <option key={k}>{k}</option>
                  ))}
                </select>
              </label>
              <label>
                {l("情景年份", "Scenario year")}
                <select
                  value={year}
                  onChange={(e) => {
                    clear();
                    setYear(+e.target.value);
                  }}
                >
                  {[2024, 2023, 2022, 2021].map((y) => (
                    <option key={y}>{y}</option>
                  ))}
                </select>
              </label>
              <label>
                {l("每组抽样次数", "Samples per group")}
                <select
                  value={samples}
                  onChange={(e) => setSamples(+e.target.value)}
                >
                  {[200, 2000, 5000, 20000].map((n) => (
                    <option value={n} key={n}>
                      {fmt(n)}
                    </option>
                  ))}
                </select>
              </label>
              <span>{l("试算地区 · 已选", "Regions · selected")} {regions.length}</span>
              <div className="rt-preset">
                {["全部", "中国", "欧洲", "清空"].map((label, i) => (
                  <button
                    key={label}
                    onClick={() =>
                      setRegions(
                        Object.keys(catalog?.regions || {}).filter((id) =>
                          id.startsWith(["", "CN-", "EU-", "none"][i]),
                        ),
                      )
                    }
                  >
                    {label}
                  </button>
                ))}
              </div>
              <div className="rt-check">
                {Object.entries(catalog?.regions || {}).map(([id, name]) => (
                  <label key={id}>
                    <input
                      type="checkbox"
                      checked={regions.includes(id)}
                      onChange={(e) =>
                        setRegions(
                          e.target.checked
                            ? [...regions, id]
                            : regions.filter((r) => r !== id),
                        )
                      }
                    />
                    {name}
                  </label>
                ))}
              </div>
              <button
                className="rt-go"
                disabled={!regions.length || !preview?.profile.ready}
                onClick={start}
              >
                {task ? task.message : l("运行情景计算", "Run scenario")}
              </button>
            </fieldset>
            {task ? (
              <div className="rt-progress-card" role="status" aria-live="polite">
                <div className="rt-progress-copy">
                  <strong>正在计算地区 LCOP</strong>
                  <span>{task.message}</span>
                  <small>{task.done} / {regions.length} 个地区完成</small>
                </div>
                <div className="rt-progress-ring" role="progressbar" aria-label="已完成地区" aria-valuemin={0} aria-valuemax={regions.length || 1} aria-valuenow={task.done} aria-valuetext={`${regions.length ? Math.round(task.done / regions.length * 100) : 0}% · ${task.done} / ${regions.length} 个地区完成`}>
                  <svg viewBox="0 0 72 72" aria-hidden="true">
                    <circle className="rt-ring-track" cx="36" cy="36" r="30" />
                    <circle className="rt-ring-value" cx="36" cy="36" r="30" style={{ strokeDashoffset: 188.5 * (1 - (regions.length ? Math.min(100, task.done / regions.length * 100) : 0) / 100) }} />
                    <text x="36" y="40">{regions.length ? Math.round(task.done / regions.length * 100) : 0}%</text>
                  </svg>
                </div>
              </div>
            ) : (
              <small>
                按年度独立计算 · 种子 42
                <br />
                使用本地系谱先验或已缓存建议
              </small>
            )}
          </section>
        </aside>
        <article>
          {error && <section role="alert">{error}</section>}
          {preview ? (
            <>
              <Scope profile={preview.profile} />
              {(full ||
                (preview.result &&
                  preview.result.regions.length <
                    Object.keys(catalog?.regions || {}).length)) && (
                <button
                  className="rt-switch"
                  disabled={!!task}
                  onClick={() => {
                    setPreview(undefined);
                    setFull(!full);
                  }}
                >
                  {full ? "返回最近一次计算" : "查看最近一次全地区结果"}
                </button>
              )}
              {preview.result ? (
                <Results key={preview.result.run} data={preview.result} />
              ) : (
                preview.profile.ready && (
                  <section>
                    {full
                      ? "该年度暂无全部地区结果。"
                      : "该年度还没有计算结果。选择地区后运行情景计算。"}
                  </section>
                )
              )}
            </>
          ) : (
            !error && <section className="rt-preflight-wait" role="status" aria-live="polite">
              <span className="rt-loading-ring" aria-hidden="true" />
              <div><strong>正在检查计算条件</strong><small>正在核查论文输入与模型基准，请稍候…</small></div>
            </section>
          )}
        </article>
      </main>
    </div>
  );
}
