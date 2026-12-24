import type { RegionalBatchJob } from "../paper/api";

export const availableYears = [2021, 2022, 2023, 2024];

export function parseYears(raw: string | null) {
  const values = raw?.split(",").map(Number) ?? [];
  return availableYears.filter(y => values.includes(y));
}

export function sourceVersion(paper: string) {
  const match = /^paper-([0-9a-f]{32})-([0-9a-f]{32})$/.exec(paper);
  return match ? { task: match[1], version: match[2] } : undefined;
}

export function paperUrl(paper: string) {
  const source = sourceVersion(paper);
  return source ? "?paperTask=" + source.task : "?paperAnalysis=1";
}

export function setupUrl(paper: string, years: number[], retry = false) {
  const source = sourceVersion(paper);
  if (!source) return "?paperAnalysis=1";
  return "?" + new URLSearchParams({
    paperTask: source.task, setup: source.version, years: years.join(","),
    ...(retry ? { retry: "1" } : {}),
  });
}

export type Batch = Pick<RegionalBatchJob, "id" | "paper" | "years">;
export function progressUrl(batch: Batch) {
  return "?" + new URLSearchParams({
    analysis: batch.paper, job: batch.id, year: String(batch.years[0]), years: batch.years.join(","),
  });
}

export function resultUrl(paper: string, year: number, id: string, batch?: Batch) {
  return "?" + new URLSearchParams({
    analysis: paper, year: String(year), id,
    ...(batch ? { fromJob: batch.id, years: batch.years.join(",") } : {}),
  });
}

const prefix = "openpytea.regional.";
// Store only identifiers and published years. Never associate an arbitrary prior run with a job.
export function rememberBatch(batch: Batch) {
  try {
    localStorage.setItem(prefix + batch.paper, JSON.stringify({
      id: batch.id, paper: batch.paper, years: batch.years,
    }));
  } catch { /* The progress URL still works without storage. */ }
}

export function recentBatch(paper: string): Batch | undefined {
  try {
    const batch = JSON.parse(localStorage.getItem(prefix + paper) || "null");
    if (batch?.paper === paper && /^[a-f0-9]{32}$/.test(batch.id) && Array.isArray(batch.years))
      return batch;
  } catch { /* Ignore unavailable or invalid local data. */ }
}

export function recordResults(job: RegionalBatchJob) {
  try {
    localStorage.setItem(prefix + "results." + job.id, JSON.stringify({
      paper: job.paper, years: job.years, results: job.results, status: job.status,
    }));
  } catch { /* Results remain available in the server catalog. */ }
}

export function savedResults(batch: Batch): Pick<RegionalBatchJob, "results" | "status"> | undefined {
  try {
    const data = JSON.parse(localStorage.getItem(prefix + "results." + batch.id) || "null");
    if (data?.paper === batch.paper && data.years.join() === batch.years.join() && data.results)
      return data;
  } catch { /* A stale bookmark must not select an unrelated result. */ }
}
