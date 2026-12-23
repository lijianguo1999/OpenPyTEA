export type Metrics = Record<string, number>;
export type Summary = {
  mean: number;
  std: number;
  cv: number;
  p05: number;
  p50: number;
  p95: number;
  box: number[];
  bins: number[][];
  n: number;
};
export type Param = {
  key: string;
  warning?: string;
  original_unit?: string;
  paper_reason?: string;
  original: number;
  value: number;
  match: string;
  unit: string;
  origin: string;
  cell?: string;
  variant?: string;
  source: string;
  sheet?: string;
  reason: string;
  sample: Summary;
  db_scores?: Metrics;
  paper_scores?: Metrics;
  scores?: Metrics;
  audit?: { original: number; source_unit: string; fx_factor: number };
  db_reason?: string;
  proxy?: {
    method: "band" | "donor" | "median" | "paper";
    factor?: number;
    source_ids?: string[];
    advice?: {
      model: string;
      G: number;
      S: number;
      reason: string;
      review: string;
    };
    calibration?:
      | { status: "constant"; n: number }
      | {
          status?: "validated";
          n: number;
          mdape: number;
          rmse_log: number;
          estimator_se?: number;
        };
  };
  parts: { id: string; axis: string; sigma: number; group: string }[];
};
export type Row = {
  route: string;
  status: string;
  attribution: {
    method: string;
    reason?: string;
    standard_errors?: Record<string, Metrics>;
    zero_fraction?: number;
    repeats?: number;
    n?: number;
  };
  waterfall: { base?: number; changes?: Metrics; reason?: string };
  cost: Metrics;
  coverage: Metrics;
  shares: Metrics;
  drivers: Metrics;
  params: Param[];
  stats: Record<string, Summary>;
};
export type Region = {
  id: string;
  name: string;
  status: string;
  reason: string;
  rows: Row[];
  comparisons: { a: string; b: string; stats: Region["pairs"] }[];
  winners?: Record<string, Metrics>;
  pairs: Record<string, Summary & { probability: number; ties: number }>;
};
export type Data = {
  regions: Region[];
  paper: string;
  name: string;
  run: string;
  analysis_id: string;
  rank: boolean;
  paired: boolean;
  grade: string;
  unit: string;
  notes: string[];
  source: string;
  historical?: boolean;
  files?: Record<string, string>;
  status?: string;
  seed: number;
  routes: {
    id: string;
    name: string;
    annual_t: number;
    product: string;
    boundary?: string;
  }[];
  labels: Record<string, string>;
  samples: number;
  year: number;
  baseline: number[];
  counts: Metrics;
  gaps: { route: string; category: string; basis: string }[];
};
export type Point = { r: Region; x: Row; id: string; name: string; s: Summary };
export const route = (x: Row) =>
  x.route === "Electrolysis" ? "低温电解" : x.route;
export const num = (v: number, d = 1) =>
  v == null
    ? "—"
    : v.toLocaleString("zh-CN", {
        maximumFractionDigits: d,
        minimumFractionDigits: d,
      });
export const pct = (v: number, d = 1) =>
  v == null ? "—" : num(100 * v, d) + "%";
export const group: Record<string, string> = {
  primary: "主排名",
  proxy: "代理估算",
  exploratory: "探索性情景",
  missing: "数据不足",
};
export const experiments: Record<string, string> = {
  E4: "综合不确定性",
  E0: "确定值",
  E1: "数据库价格",
  E2: "论文参数",
  E3: "迁移与代理",
};
export const palettes = [
  "#057b75",
  "#466cb1",
  "#e19641",
  "#70bcb0",
  "#87599d",
  "#d16656",
  "#8599ac",
];
export const api = "/api/regional-tea/analyses";
export const compare = (r: Region, e: string) => r.pairs?.[e]?.probability;
export function download(name: string, text: string) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(
    new Blob(["\ufeff", text], { type: "text/plain;charset=utf-8" }),
  );
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
export function csv(rows: Point[], e: string, data: Data, pairLabel: string) {
  const matrix = [
    [
      "论文",
      "运行批次",
      "分析批次",
      "证据等级",
      "需复核报价",
      "情景年份",
      "地区",
      "代码",
      "组别",
      "技术",
      "实验",
      "均值 " + data.unit,
      "P5",
      "P50",
      "P95",
      "CV",
      pairLabel || "无配对",
      "直接覆盖率 E0",
      "代理覆盖率 E0",
      "论文覆盖率 E0",
    ],
    ...rows.map(({ r, x, s }) => [
      data.paper,
      data.run,
      data.analysis_id,
      data.grade,
      x.params
        .filter((m) => m.warning)
        .map((m) => m.key)
        .join(" / "),
      data.year,
      r.name,
      r.id,
      group[x.status],
      route(x),
      e,
      s.mean,
      s.p05,
      s.p50,
      s.p95,
      s.cv,
      data.paired ? compare(r, e) : "",
      x.coverage.local,
      x.coverage.proxy ??
        (x.coverage.spec == null ? "" : x.coverage.spec + x.coverage.donor),
      x.coverage.paper,
    ]),
  ];
  download(
    data.paper + "-" + data.year + "-" + e + ".csv",
    matrix
      .map((row) =>
        row
          .map((t) => '"' + String(t ?? "").replaceAll('"', '""') + '"')
          .join(","),
      )
      .join("\r\n"),
  );
}
