import { useEffect, useRef, useState } from "react";
import * as echarts from "echarts";
import cn from "./maps/CN.json";
import eu from "./maps/EU.json";
import {
  num,
  pct,
  group,
  compare,
  palettes,
  type Region,
  type Point,
  type Data,
} from "./model";
for (const [key, data] of Object.entries({ CN: cn, EU: eu }))
  echarts.registerMap(key, data as Parameters<typeof echarts.registerMap>[1]);
const axis = {
  axisLine: { show: false },
  axisTick: { show: false },
  axisLabel: { color: "#52677c" },
  splitLine: { lineStyle: { color: "#e6edf1" } },
};
const grid = { left: 65, right: 28, top: 45, bottom: 38 };
const cross = { trigger: "axis", confine: true };
export function Chart({
  options,
  height = 340,
  pick,
}: {
  options: object;
  height?: number;
  pick?: (name: string) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const chart = echarts.init(ref.current!, undefined, { renderer: "svg" });
    chart.setOption({
      animation: false,
      color: palettes,
      textStyle: { fontFamily: "inherit", color: "#41576a" },
      tooltip: { confine: true },
      ...options,
    });
    chart.on("click", (p) => pick?.(p.name));
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(ref.current!);
    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [options, pick]);
  return <div ref={ref} style={{ height, width: "100%" }} />;
}

export function Geo({
  rows,
  regions,
  exp,
  metric,
  unit,
  pairLabel,
  pick,
}: {
  rows: Point[];
  regions: Region[];
  exp: string;
  metric: string;
  unit: string;
  pairLabel: string;
  pick: (id: string) => void;
}) {
  const value = (p: Point) =>
    metric === "probability"
      ? compare(p.r, exp) * 100
      : metric === "coverage"
        ? 100 * p.x.coverage.local
        : metric === "cv"
          ? p.s.cv * 100
          : p.s[metric as "mean" | "p50" | "p95" | "p05"];
  const title = (id: string) => {
    const p = rows.find((x) => x.r.id === id);
    const region = regions.find((r) => r.id === id);
    if (!p)
      return (
        (region?.name || id) +
        " · " +
        (region?.status === "missing" ? "数据不足" : "未列入筛选")
      );
    return (
      p.r.name +
      " / " +
      group[p.x.status] +
      "<br/>P50 " +
      num(p.s.p50, 2) +
      " " +
      unit +
      "<br/>P5–P95 " +
      num(p.s.p05) +
      " – " +
      num(p.s.p95) +
      (pairLabel ? "<br/>" + pairLabel + " " + pct(compare(p.r, exp), 2) : "") +
      "<br/>当地直接覆盖 " +
      pct(p.x.coverage.local)
    );
  };
  return (
    <GeoMap
      regions={regions}
      rows={rows.map((p) => ({ id: p.r.id, value: value(p) }))}
      percent={["probability", "coverage", "cv"].includes(metric)}
      title={title}
      pick={pick}
    />
  );
}

export function GeoMap({
  regions,
  rows,
  percent,
  title,
  pick,
}: {
  regions: { id: string }[];
  rows: { id: string; value: number }[];
  percent: boolean;
  title: (id: string) => string;
  pick: (id: string) => void;
}) {
  const [mode, set] = useState("CN");
  const land = regions.some((r) => r.id.startsWith(mode))
    ? mode
    : (regions[0]?.id.slice(0, 2) ?? mode);
  const list = rows.filter((p) => p.id.startsWith(land));
  const values = list.map((p) => p.value);
  const min = Math.min(...values),
    max = Math.max(...values);
  return (
    <>
      <div className="b-map-control">
        {["CN", "EU"].map((k) => (
          <button
            key={k}
            disabled={!regions.some((r) => r.id.startsWith(k))}
            data-active={land === k}
            onClick={() => set(k)}
          >
            {k === "CN" ? "中国" : "欧洲"}
          </button>
        ))}
      </div>
      <Chart
        height={342}
        pick={pick}
        options={{
          tooltip: { formatter: (p: { name: string }) => title(p.name) },
          visualMap: list.length
            ? {
                min: Math.floor(min),
                max: Math.max(Math.floor(min) + 1, Math.ceil(max)),
                orient: "horizontal",
                left: "center",
                bottom: 0,
                itemWidth: 10,
                itemHeight: 135,
                text: [
                  num(max) + (percent ? "%" : ""),
                  num(min) + (percent ? "%" : ""),
                ],
                inRange: {
                  color: ["#9ce3cd", "#2ba39c", "#215c85", "#1b305b"],
                },
              }
            : undefined,
          series: [
            {
              type: "map",
              map: land,
              roam: true,
              scaleLimit: { min: 1, max: 8 },
              top: 7,
              bottom: 45,
              left: "center",
              selectedMode: false,
              aspectScale: land === "CN" ? 0.82 : 0.62,
              itemStyle: {
                areaColor: "#e4ebf0",
                borderColor: "#fff",
                borderWidth: 0.7,
              },
              emphasis: {
                label: { show: false },
                itemStyle: { areaColor: "#f0af56" },
              },
              data: list.map((p) => ({ name: p.id, value: p.value })),
            },
          ],
        }}
      />
      <small>
        灰色为无结果或未选中。滚轮缩放，点击查看。底图{" "}
        {land === "CN" ? "DataV" : "Natural Earth，欧洲视窗"}。
      </small>
    </>
  );
}

export function Risk({
  rows,
  pick,
}: {
  rows: Point[];
  pick: (id: string) => void;
}) {
  return (
    <Chart
      pick={pick}
      options={{
        grid,
        tooltip: {
          formatter: (a: { data: { name: string; value: number[] } }) =>
            a.data.name +
            "<br/>P50 " +
            num(a.data.value[0]) +
            "<br/>CV " +
            num(a.data.value[1], 2) +
            "%",
        },
        xAxis: { ...axis, type: "value", scale: true },
        yAxis: { ...axis, type: "value", axisLabel: { formatter: "{value}%" } },
        series: [
          {
            type: "scatter",
            symbolSize: 11,
            data: rows.map((p) => ({
              name: p.name,
              value: [p.s.p50, p.s.cv * 100],
              itemStyle: {
                color:
                  palettes[
                    [...new Set(rows.map((v) => v.x.route))].indexOf(
                      p.x.route,
                    ) % palettes.length
                  ],
              },
            })),
          },
        ],
      }}
    />
  );
}

export function Stack({
  rows,
  kind,
  data,
  percent = true,
}: {
  rows: Point[];
  kind: "cost" | "coverage" | "shares" | "drivers";
  data: Data;
  percent?: boolean;
}) {
  const names: Record<string, string> = {
    ...data.labels,
    db: "数据库",
    paper: kind === "coverage" ? "论文迁移" : "论文参数",
    transfer: "迁移及代理",
    local: "当地直接",
    proxy: "代理",
    spec: "规格代理",
    donor: "地区代理",
    fixed_price: "用户固定价",
    unassigned: "未分配",
  };
  const keys = [...new Set(rows.flatMap((p) => Object.keys(p.x[kind])))];
  return (
    <Chart
      height={Math.max(300, rows.length * 34 + 115)}
      options={{
        grid: { ...grid, left: 136, top: 76 },
        legend: { type: "scroll" },
        tooltip: {
          ...cross,
          valueFormatter: (v: number) => num(v, 2) + (percent ? "%" : ""),
        },
        yAxis: {
          ...axis,
          type: "category",
          inverse: true,
          data: rows.map((p) => p.name),
          axisLabel: { interval: 0, fontSize: 11 },
        },
        xAxis: {
          ...axis,
          type: "value",
          max: percent ? 100 : undefined,
          axisLabel: { formatter: percent ? "{value}%" : "{value}" },
        },
        series: keys.map((k) => ({
          name: names[k] || k,
          type: "bar",
          stack: "x",
          barMaxWidth: 18,
          data: rows.map(
            (p) =>
              (p.x[kind][k] || 0) *
              (percent
                ? 100 /
                  (kind === "cost"
                    ? Object.values(p.x.cost).reduce(
                        (a, v) => a + Math.max(0, v),
                        0,
                      ) || 1
                    : 1)
                : 1),
          ),
        })),
      }}
    />
  );
}

export function Distribution({
  rows,
  exp,
  diff = false,
  unit,
  note,
}: {
  rows: Point[];
  unit: string;
  note?: string;
  exp: string;
  diff?: boolean;
}) {
  const sets = rows
    .filter((p, i) => !diff || rows.findIndex((t) => t.r.id === p.r.id) === i)
    .map((p) => ({
      name: diff ? p.r.name : p.name,
      s: diff ? p.r.pairs[exp] : p.s,
    }));
  return (
    <SamplePlots sets={sets} diff={diff} unit={unit} differenceNote={note} />
  );
}

type PlotSeries = {
  name: string;
  s: {
    n: number;
    step?: number;
    box: number[];
    bins: number[][];
    mean: number;
    std: number;
    p50: number;
  };
};
export function SamplePlots({
  sets,
  diff = false,
  unit = "USD/t",
  differenceNote = "",
}: {
  sets: PlotSeries[];
  diff?: boolean;
  unit?: string;
  differenceNote?: string;
}) {
  const [type, set] = useState("频率");
  const steps = [...new Set(sets.map((v) => v.s.step ?? 25))];
  const box = type === "箱线" && !diff;
  const series = sets.map(({ name, s }) => {
    let count = 0;
    const bins = new Map(s.bins as [number, number][]);
    const step = s.step ?? 25;
    const coords = Array.from(
      { length: 1 + Math.round((s.bins.at(-1)![0] - s.bins[0][0]) / step) },
      (_, i) => s.bins[0][0] + i * step,
    );
    return {
      name,
      type: "line",
      showSymbol: coords.length === 1,
      areaStyle: type === "频率" ? { opacity: 0.09 } : undefined,
      data: coords.map((a) => {
        const n = bins.get(a) || 0;
        count += n;
        return [
          coords.length === 1 ? s.mean : a,
          (100 * (type === "累计" ? count : n)) / s.n,
        ];
      }),
    };
  });
  return (
    <>
      <div className="b-toggle">
        {(diff ? ["频率", "累计"] : ["频率", "累计", "箱线", "小提琴"]).map(
          (k) => (
            <button key={k} data-active={k === type} onClick={() => set(k)}>
              {k}
            </button>
          ),
        )}
      </div>
      {type === "小提琴" ? (
        <Violins rows={sets} />
      ) : (
        <Chart
          options={{
            legend: box ? undefined : { type: "scroll" },
            grid: { ...grid, top: 59 },
            tooltip: box
              ? {}
              : { ...cross, valueFormatter: (n: number) => num(n, 2) + "%" },
            xAxis: box
              ? {
                  type: "category",
                  data: sets.map((v) => v.name),
                  axisLabel: { rotate: 15 },
                }
              : { ...axis, type: "value", scale: true },
            yAxis: {
              ...axis,
              type: "value",
              scale: box,
              axisLabel: { formatter: box ? "{value}" : "{value}%" },
            },
            series: box
              ? [{ type: "boxplot", data: sets.map((v) => v.s.box) }]
              : series,
          }}
        />
      )}
      <small>
        {type === "小提琴"
          ? "由分档频数平滑，宽度按各组峰值归一。白点为 P50。"
          : box
            ? "最小值、四分位数、中位数及最大值"
            : "每档 " + steps.join(" / ") + " " + unit + "，按档中心展示。"}
        {diff ? differenceNote : ""}
      </small>
    </>
  );
}

function Violins({ rows }: { rows: PlotSeries[] }) {
  const min = Math.min(...rows.map((p) => p.s.box[0])) - 50;
  const max = Math.max(...rows.map((p) => p.s.box[4])) + 50;
  const pos = (v: number) => 140 + ((v - min) / (max - min)) * 420;
  const height = rows.length * 67 + 44;
  return (
    <svg
      role="img"
      aria-label="各组成本小提琴图"
      width="100%"
      viewBox={"0 0 600 " + height}
    >
      {rows.map(({ s, name }, i) => {
        const bins = new Map(s.bins as [number, number][]);
        const step = s.step ?? 25;
        const start = s.bins[0][0] - 2 * step;
        const count = 5 + (s.bins.at(-1)![0] - s.bins[0][0]) / step;
        const smooth = Array.from({ length: count }, (_, idx) =>
          [1, 4, 6, 4, 1].reduce(
            (sum, w, j) =>
              sum + w * (bins.get(start + (idx + j - 2) * step) || 0),
            0,
          ),
        );
        const peak = Math.max(...smooth);
        const edge = (dir: number) =>
          smooth.map((v, j) =>
            [pos(start + j * step), (dir * 26 * v) / peak].join(","),
          );
        return (
          <g key={name} transform={"translate(0," + (36 + 67 * i) + ")"}>
            <title>{name + " P50 " + num(s.p50, 2)}</title>
            <text fontSize={13} y={4} fill="#29445a">
              {name}
            </text>
            <path d="M140 0H560" stroke="#d5e1e8" />
            {s.std > 1e-8 && (
              <polygon
                points={edge(1).concat(edge(-1).reverse()).join(" ")}
                fill={palettes[i % palettes.length]}
                opacity={0.86}
              />
            )}
            <circle cx={pos(s.p50)} r={4} fill="white" stroke="#183245" />
          </g>
        );
      })}
      {[0, 0.25, 0.5, 0.75, 1].map((t) => (
        <text
          key={t}
          x={140 + t * 420}
          y={height - 12}
          textAnchor="middle"
          fontSize={12}
        >
          {num(min + t * (max - min), 0)}
        </text>
      ))}
    </svg>
  );
}

export function Waterfall({ p, data }: { p: Point; data: Data }) {
  const w = p.x.waterfall;
  if (w.base == null || !w.changes)
    return <p>{w.reason || "没有可核对的原始基准"}</p>;
  const baseline = w.base,
    levels = [baseline],
    changes = Object.values(w.changes);
  for (const v of changes) levels.push(levels.at(-1)! + v);
  const base = [
    0,
    ...changes.map((_, i) => Math.min(levels[i], levels[i + 1])),
    0,
  ];
  const values = [baseline, ...changes, p.x.stats.E0.mean];
  const labels = [
    "论文",
    ...Object.keys(w.changes).map((k) => data.labels[k] || k),
    "目标",
  ];
  return (
    <Chart
      height={270}
      options={{
        grid: { left: 57, right: 10, top: 28, bottom: 69 },
        tooltip: {
          formatter: (q: { dataIndex: number }) =>
            labels[q.dataIndex] + " " + num(values[q.dataIndex], 2),
        },
        xAxis: {
          ...axis,
          type: "category",
          axisLabel: { rotate: 39, interval: 0 },
          data: labels,
        },
        yAxis: { ...axis, type: "value" },
        series: [
          {
            type: "bar",
            stack: "cost",
            silent: true,
            itemStyle: { color: "transparent" },
            data: base,
          },
          {
            type: "bar",
            stack: "cost",
            data: values.map((v, i) => ({
              value: Math.abs(v),
              itemStyle: {
                color:
                  i === 0 || i === values.length - 1
                    ? palettes[1]
                    : v >= 0
                      ? palettes[2]
                      : palettes[0],
              },
            })),
          },
        ],
      }}
    />
  );
}
