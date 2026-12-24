import { useEffect, useState } from "react";
import { useLocale, tr } from "../i18n";
import type { RegionalBatchJob } from "../paper/api";
import BatchPath from "./BatchPath";
import { savedResults, recordResults, resultUrl, setupUrl, sourceVersion, type Batch } from "./workflow";

export default function BatchProgress({ batch }: { batch: Batch }) {
  const { locale } = useLocale();
  const l = (zh: string, en: string) => tr(locale, zh, en);
  const [job, setJob] = useState<RegionalBatchJob>();
  const [issue, setIssue] = useState<"missing" | "network" | "mismatch">();
  const [refresh, retry] = useState(0);
  const { paper, id } = batch;
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    let timer: number | undefined;
    async function poll() {
      try {
        const response = await fetch("/api/regional-tea/jobs/" + encodeURIComponent(id), { cache: "no-store", signal });
        if (signal.aborted) return;
        if (response.status === 404) {
          setIssue("missing");
          return;
        }
        if (!response.ok) throw Error();
        const status: RegionalBatchJob = await response.json();
        if (signal.aborted) return;
        if (status.paper !== paper || !status.years?.length || !status.results) {
          setIssue("mismatch");
          return;
        }
        const snapshot = { ...status, id };
        setJob(snapshot);
        setIssue(undefined);
        if (status.status !== "running" || Object.keys(status.results).length)
          recordResults(snapshot);
        if (status.status === "running") timer = window.setTimeout(poll, 1200);
      } catch {
        if (!signal.aborted) setIssue("network");
      }
    }
    void poll();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [paper, id, refresh]);

  const years = job?.years ?? batch.years;
  const saved = issue === "missing" ? savedResults(batch) : undefined;
  const results = job?.results ?? saved?.results ?? {};
  const unfinished = years.filter(y => !results[y]?.analysis_id);
  const complete = years.length - unfinished.length;
  const failed = job?.status === "failed" || saved?.status === "failed";
  const running = job?.status === "running" && !issue;
  const source = sourceVersion(paper);
  const title = issue ? l("无法获取批次状态", "Batch status unavailable")
    : failed ? l("批量计算中断", "Batch interrupted")
    : running ? l("正在计算地区 LCOP", "Calculating regional LCOP")
    : job ? l("批量计算完成", "Batch completed") : l("正在读取进度…", "Loading progress…");
  const details = issue === "missing"
    ? l("任务记录已过期或服务已重启。仅显示已确认的本批次结果，其他年份的状态未知。", "The job expired or the server restarted. Only confirmed results are shown. Other years have unknown status.")
    : issue === "network" ? l("连接失败，请重试读取进度。", "Connection failed. Retry loading progress.")
    : issue === "mismatch" ? l("任务与当前论文版本不匹配。", "The job does not match this paper version.")
    : failed ? l("已完成的年份仍可查看。重试前请确认剩余年份的设置。", "Completed years are available. Review the remaining years before retrying.")
    : running ? l("离开本页后，计算仍会继续。可从论文分析返回批次进度。", "The job continues if you leave. Return from Paper analysis to check progress.") : "";
  return (
    <div className="batch-app regional-analysis">
      <header><div className="b-wrap">
        <BatchPath paper={paper} years={years} step="progress" />
        {source && <a href={setupUrl(paper, years)}>{l("返回设置", "Back to settings")}</a>}
        {years.map(y => results[y]?.analysis_id ? <a key={y} className="lcop-primary"
          href={resultUrl(paper, y, results[y].analysis_id, { ...batch, years })}>
          {y} · {l("查看 LCOP 结果", "View LCOP results")}
        </a> : null)}
      </div></header>
      <main className="lcop-stage">
        <div className="lcop-heading">
          <div>
            <span className="lcop-caption">{l("批次", "Batch")} · {id.slice(0, 8)}</span>
            <h1 role="status">{title}</h1>
            {details && <p role={issue || failed ? "alert" : undefined}>{details}</p>}
          </div>
        </div>
        <section>
          <div className="b-head">
            <h2>{l("年度结果", "Annual results")} · {complete} / {years.length}</h2>
            {job && <span>{job.done} / {job.total} {l("个地区计算完成", "region calculations finished")}</span>}
          </div>
          {job && <progress aria-label={l("LCOP 计算进度", "LCOP progress")} value={job.done} max={job.total || 1} />}
          {running && <p aria-live="polite">{l(job.message, (job.year ?? "") + " · Processing regions and preparing reports…")}</p>}
          {years.map(year => {
            const result = results[year]?.analysis_id;
            return <div key={year} className="lcop-year-row" data-complete={!!result}>
              <strong>{year}</strong>
              <span>{result ? l("已完成", "Completed") : issue ? l("未确认", "Unknown")
                : failed ? l("未完成", "Unfinished") : job?.year === year ? l("处理中", "Processing") : l("等待中", "Pending")}</span>
              {result && <a className="lcop-primary" href={resultUrl(paper, year, result, { ...batch, years })}>
                {l("查看已完成结果", "View results")} →
              </a>}
            </div>;
          })}
          {(issue || failed) && <div className="lcop-actions">
            {issue === "network" && <button onClick={() => retry(n => n + 1)}>{l("重新读取进度", "Retry connection")}</button>}
            {source && failed && unfinished.length > 0 &&
              <a className="lcop-primary" href={setupUrl(paper, unfinished, true)}>{l("重试未完成年份", "Retry unfinished years")}</a>}
          </div>}
        </section>
      </main>
    </div>
  );
}
