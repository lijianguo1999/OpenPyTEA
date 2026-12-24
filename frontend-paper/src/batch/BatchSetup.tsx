import { useEffect, useRef, useState } from "react";
import { useLocale, tr } from "../i18n";
import { regionalPreflight, startRegionalBatch, type RegionalPreflight } from "../paper/api";
import type { Task, Version } from "../paper/model";
import type { ScenarioChange } from "../paper/scenario";
import RegionalDiagnostics from "../paper/RegionalDiagnostics";
import BatchPath from "./BatchPath";
import { availableYears, parseYears, progressUrl, recentBatch, rememberBatch, resultUrl } from "./workflow";

type RecordInfo = { year: number; paper: string; analysis_id: string; regions: number; samples: number };

export default function BatchSetup({ task, version, edit }: {
  task: Task;
  version: Version;
  edit: (row: ScenarioChange) => void;
}) {
  const { locale } = useLocale();
  const l = (zh: string, en: string) => tr(locale, zh, en);
  const params = new URLSearchParams(location.search);
  const retry = params.has("retry");
  const paper = "paper-" + task.id + "-" + version.id;
  const previous = recentBatch(paper);
  const [years, setYears] = useState(() => {
    const selected = parseYears(params.get("years"));
    return selected.length ? selected : [2024];
  });
  const [records, setRecords] = useState<RecordInfo[]>([]);
  const [check, setCheck] = useState<RegionalPreflight>();
  const [approved, approve] = useState(false);
  const [error, setError] = useState("");
  const [refresh, refreshCheck] = useState(0);
  const [submitting, setSubmitting] = useState(false);
  const pending = useRef(false);
  const versionId = version.id!;
  const request = { paper_task_id: task.id, version_id: versionId, years, samples: 2000 };
  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/regional-tea/analyses?paper=" + encodeURIComponent(paper), { signal: controller.signal })
      .then(r => r.ok ? r.json() : [])
      .then((rows: RecordInfo[]) => {
        if (!controller.signal.aborted) setRecords(rows.filter(row => row.paper === paper));
      })
      .catch(() => {});
    return () => controller.abort();
  }, [paper]);

  useEffect(() => {
    if (!years.length) return;
    let active = true;
    const timer = window.setTimeout(() => {
      regionalPreflight({ paper_task_id: task.id, version_id: versionId, years, samples: 2000 })
        .then(value => {
          if (!active) return;
          if (value.paper !== paper || [...value.years].sort().join() !== years.join())
            throw Error(locale === "en" ? "Preflight scope mismatch" : "检查结果与所选版本或年份不符");
          setCheck(value);
        })
        .catch(e => { if (active) setError(String(e)); });
    }, 100);
    return () => { active = false; window.clearTimeout(timer); };
  }, [paper, years, task.id, versionId, refresh, locale]);

  function selectYears(next: number[]) {
    setCheck(undefined);
    approve(false);
    setError("");
    setYears(next);
    params.set("years", next.join());
    history.replaceState(null, "", "?" + params);
  }
  const uniform = check?.variation?.some(v => v.level === "none");
  const ready = check?.ready && years.length && (!uniform || approved) && !submitting;
  const mapping = check?.economic_mapping;
  async function submit() {
    if (!ready || pending.current) return;
    pending.current = true;
    setSubmitting(true);
    setError("");
    try {
      const job = await startRegionalBatch({ ...request, acknowledge_uniform: !!uniform && approved });
      rememberBatch(job);
      window.location.assign(progressUrl(job));
    } catch (e) {
      setError(String(e));
      setSubmitting(false);
      pending.current = false;
    }
  }
  return (
    <div className="paper">
      <header className="paper-toolbar">
        <div className="paper-toolbar-inner">
          <BatchPath paper={paper} years={years} step="setup" />
          {previous && <a href={progressUrl(previous)}>{l("查看最近批次", "Latest batch")}</a>}
        </div>
      </header>
      <div className="lcop-stage">
        <div className="lcop-heading">
          <div>
            <span className="lcop-caption">{task.file} · v{task.versions.indexOf(version) + 1} · {version.title}</span>
            <h1>{l("批量 LCOP 设置", "Batch LCOP settings")}</h1>
            <p>{l("每年计算全部可用地区，每组抽样 2,000 次。提交会创建新批次，已启动的任务和已保存结果不受影响。", "All available regions per year, 2,000 samples per group. Starting a new batch leaves running jobs and saved results intact.")}</p>
          </div>
        </div>
        <section className="card paper-regional-setup">
          {retry && <p>{l("已预选上次未完成的年份。请核对后提交。", "Unfinished years are preselected. Review them before submitting.")}</p>}
          <fieldset className="paper-regional-years" disabled={submitting}>
            <legend>{l("分析年份", "Analysis years")}</legend>
            {availableYears.map(y => <label key={y}>
              <input type="checkbox" checked={years.includes(y)}
                onChange={e => selectYears(e.target.checked ? [...years, y].sort() : years.filter(v => v !== y))} />
              {y}
            </label>)}
          </fieldset>
          {!years.length && <p role="alert">{l("至少选择一个年份。", "Select at least one year.")}</p>}
          {!!years.length && !check && !error && <p role="status" className="paper-checking-indicator">
            <span className="paper-loading-ring" />{l("正在检查报价与计算条件…", "Checking quotes and inputs…")}
          </p>}
          {check && <>
            <p className={check.ready ? "paper-regional-summary" : "paper-regional-error"} role="status">
              {check.ready ? l("前置检查通过", "Preflight passed") : l("前置检查未通过", "Preflight failed")}
              {" · "}{years.map(y => y + " / " + check.region_counts[y] + l(" 个地区", " regions")).join(" · ")}
            </p>
            {check.errors.map(msg => <p key={msg} role="alert">{msg}</p>)}
            <RegionalDiagnostics check={check} version={version} approved={approved} approve={approve} disabled={submitting} edit={edit} />
            {check.profile.notes?.filter(n => n.includes("基年")).map(n => <p key={n}>{n}</p>)}
            {mapping && <MappingReport mapping={mapping} />}
          </>}
          {error && <p role="alert">{error}</p>}
          <div className="lcop-actions">
            {(error || check && !check.ready) && <button className="btn-secondary" disabled={submitting}
              onClick={() => { selectYears(years); refreshCheck(n => n + 1); }}>
              {l("重新检查", "Retry checks")}
            </button>}
            <button className="lcop-primary" disabled={!ready} onClick={submit}>
              {submitting ? l("正在提交…", "Submitting…") : l("开始批量计算", "Start batch")}
            </button>
          </div>
        </section>
        {!!records.length && <details className="card">
          <summary>{l("本版本历史结果", "Saved results for this version")} · {records.length}</summary>
          {records.map(row => <div key={row.analysis_id} className="lcop-year-row">
            <strong>{row.year}</strong>
            <span>{row.regions}{l(" 个地区", " regions")} · {row.samples}{l(" 次抽样", " samples")} · {row.analysis_id.slice(0, 8)}</span>
            <a href={resultUrl(paper, row.year, row.analysis_id)}>{l("查看结果", "View results")}</a>
          </div>)}
        </details>}
      </div>
    </div>
  );
}

function MappingReport({ mapping: m }: { mapping: NonNullable<RegionalPreflight["economic_mapping"]> }) {
  const en = useLocale().locale === "en";
  const labels = en
    ? { fixed: "Fixed price", mapped: "Matched", api_suggested: "API suggestion", paper_migration: "Annual costs from paper", paper_fallback: "Paper price" }
    : { fixed: "固定价格", mapped: "匹配", api_suggested: "API 建议匹配", paper_migration: "年度费用按论文基准迁移", paper_fallback: "保留论文价格迁移" };
  const coverage = (ratio: number | null, count: number, total: number) =>
    ratio == null ? "—" : Math.round(ratio * 100) + "% (" + count + "/" + total + ")";
  return (
    <section className="paper-regional-mapping">
      <p><strong>{en ? "Commodity matching" : "经济参数商品匹配"}</strong> · {m.mapped}/{m.total}
        {(["fixed","paper_fallback","paper_migration","api_suggested"] as const).map(k =>
          m[k] ? <span key={k}> · {labels[k]} {m[k]}</span> : null)}
      </p>
      <p>{en ? "Compatible quotes for matched items" : "已匹配商品的兼容报价可用率"} {coverage(m.quote_coverage, m.quote_available, m.quote_total)}</p>
      <p>{en ? "Quote coverage of eligible items" : "可采用地区报价的经济项覆盖率"} {coverage(m.modeled_quote_coverage, m.modeled_quote_available, m.modeled_quote_total)}</p>
      {m.paper_fallback > 0 && <p className="paper-regional-error">{en ? "Paper prices do not reflect regional differences." : "沿用论文价格的参数无法体现地区价格差异。"}</p>}
      {m.paper_migration > 0 && <p className="paper-regional-error">{en ? "Some annual costs use the paper basis instead of regional quotes." : "部分年度费用按论文基准迁移，未使用地区报价。"}</p>}
      {m.quote_missing > 0 && <p className="paper-regional-error">{en ? "Missing compatible quotes fall back to adjusted paper prices." : "部分地区缺少单位兼容的报价，计算时将回退到论文迁移价格。"}</p>}
      {m.api_suggested > 0 && <p className="paper-regional-error">{en ? "Review API suggestions. Starting the batch confirms these mappings." : "请复核 API 建议。点击开始批量计算即确认采用本次映射。"}</p>}
      <details>
        <summary>{en ? "Review mappings by route" : "查看路线级经济参数映射"}</summary>
        <div className="paper-regional-mapping-list">
          {m.items.map(item => <p key={item.route + "/" + item.key}>
            <strong>{item.route} · {item.key}</strong> · {labels[item.status]} {item.commodity} ({item.method}) · {item.reason}
            {Object.entries(item.distinct_by_year ?? {}).map(([year, count]) =>
              <small key={year}> · {year} / {count}{en ? " distinct quotes" : " 种有效报价"}</small>)}
            {item.quote_total > 0 && <small> · {en ? "Coverage" : "报价覆盖"} {item.quote_available}/{item.quote_total}
              {item.quote_missing_regions.length > 0 && " · " + (en ? "Missing " : "缺价 ") + item.quote_missing_regions.join(", ")}
            </small>}
          </p>)}
        </div>
      </details>
    </section>
  );
}
