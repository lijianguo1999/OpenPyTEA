import { Workbook, SpreadsheetFile } from "@oai/artifact-tool";
import fs from "node:fs/promises";
import path from "node:path";
const data = JSON.parse(
  await fs.readFile(
    path.join(process.argv[2], "../data/dashboard_data.json"),
    "utf8",
  ),
);
const tables = [];
const regions = data.regions,
  valid = regions.filter((r) => r.rows.length);
const rows = valid.flatMap((r) => r.rows.map((x) => ({ r, x })));
const status = (r) =>
  ({
    primary: "主排名",
    exploratory: "探索性情景",
    proxy: "代理估算",
    missing: "数据不足",
  })[r.status];
const key = ({ r, x }) => [
  r.id,
  r.name,
  status(r),
  x.route === "GAP" ? "GAP" : "低温电解",
];
const head = ["地区代码", "地区", "分组", "路线"];
const width = [13, 19, 16, 15];
const cost = "#,##0.00",
  price = "#,##0.000000",
  pct = "0.00%";
const metrics = (from, to, format) =>
  Object.fromEntries(
    Array.from({ length: to - from + 1 }, (_, i) => [i + from, format]),
  );
function legacyFiles(){
const pairs = valid.flatMap((r) =>
  Object.entries(r.pairs).map(([e, p]) => [
    r.id,
    r.name,
    status(r),
    e,
    p.n,
    p.gap_wins,
    p.ties,
    p.p05,
    p.p50,
    p.p95,
    null,
  ]),
);
const dims = [
  "fixed_capital",
  "fixed_opex",
  "electricity_kWh",
  "co2_kg",
  "activated_charcoal_norit_kg",
  "deionized_water_m3",
];
const params = rows.flatMap((row) => row.x.params.map((p) => ({ row, p })));
const files = {
  lcop_comparison: [
    [
      "综合成本",
      "2024 年制 CO 成本区间（USD/t CO）",
      "D01 综合情景，按组别和中位成本排序。建厂地区系数取 1，未披露费用不在区间内。",
      [...head, "E0 确定值", "E4 均值", "P5", "P50", "P95", "标准差", "CV"],
      rows
        .slice()
        .sort(
          (a, b) =>
            status(a.r).localeCompare(status(b.r), "zh") ||
            a.x.stats.E4.p50 - b.x.stats.E4.p50,
        )
        .map((v) => {
          const s = v.x.stats.E4;
          return [
            ...key(v),
            v.x.stats.E0.mean,
            s.mean,
            s.p05,
            s.p50,
            s.p95,
            s.std,
            null,
          ];
        }),
      [...width, 15, 15, 14, 14, 14, 14, 14],
      { ...metrics(4, 9, cost), 10: pct },
      10,
      (i) => "=IFERROR(K" + i + "/G" + i + ',"n.a.")',
    ],
    [
      "配对成本差",
      "低温电解减 GAP（USD/t CO）",
      "同一地区和实验内配对。差值为正表示 GAP 的成本较低。",
      [
        "地区代码",
        "地区",
        "分组",
        "实验",
        "样本数",
        "GAP 较低次数",
        "持平",
        "差值 P5",
        "差值 P50",
        "差值 P95",
        "GAP 较低概率",
      ],
      pairs,
      [...width, 12, 19, 10, 16, 16, 16, 20],
      { ...metrics(4, 6, "#,##0"), ...metrics(7, 9, cost), 10: pct },
      10,
      (i) => "=IFERROR(G" + i + "/F" + i + ',"n.a.")',
    ],
    [
      "分组实验",
      "五组实验的 LCOP 分布（USD/t CO）",
      "E0 确定值，E1 库价，E2 论文，E3 迁移和代理，E4 综合。每组 " +
        data.samples +
        " 次。",
      [...head, "实验", "均值", "标准差", "P5", "P50", "P95"],
      rows.flatMap((v) =>
        Object.entries(v.x.stats).map(([k, s]) => [
          ...key(v),
          k,
          s.mean,
          s.std,
          s.p05,
          s.p50,
          s.p95,
        ]),
      ),
      [...width, 11, 16, 16, 16, 16, 16],
      metrics(5, 9, cost),
    ],
    [
      "成本构成",
      "确定性成本构成（USD/t CO）",
      "合计为 E0，空白为该路线不使用的物料。",
      [...head, ...dims.map((k) => data.labels[k]), "合计"],
      rows.map((v) => [
        ...key(v),
        ...dims.map((k) => v.x.cost[k] ?? null),
        null,
      ]),
      [...width, 16, 16, 14, 14, 14, 15, 16],
      metrics(4, 10, cost),
      10,
      (i) => "=SUM(F" + i + ":K" + i + ")",
    ],
  ],
  economic_coverage: [
    [
      "地区覆盖",
      "2024 年经济情景覆盖与分组",
      "跨区电价、IC 或 ID 外推及缺活性炭的地区仅供探索。",
      ["代码", "地区", "分组", "依据"],
      regions.map((r) => [r.id, r.name, status(r), r.reason]),
      [15, 21, 17, 95],
      {},
    ],
    [
      "成本覆盖",
      "按已建模年化成本计算的覆盖率",
      "E0 成本份额。代理包含物料规格、工业电价档位和地区代理。未量化费用不进分母。",
      [...head, "当地直接", "代理", "论文迁移", "合计"],
      rows.map((v) => [
        ...key(v),
        v.x.coverage.local,
        v.x.coverage.proxy,
        v.x.coverage.paper,
        null,
      ]),
      [...width, 20, 18, 18, 16],
      metrics(4, 7, pct),
      7,
      (i) => "=SUM(F" + i + ":H" + i + ")",
    ],
    [
      "未量化费用",
      "D01 未披露的年度费用",
      "缺失项保留原文提取依据，未假设为实际零消耗。",
      ["技术", "类别", "依据"],
      data.gaps.map((g) => [
        g.route.includes("GAP") ? "GAP" : "低温电解",
        g.category,
        g.basis,
      ]),
      [16, 28, 106],
      {},
    ],
  ],
  uncertainty_analysis: [
    [
      "方差来源",
      "E4 方差份额",
      "对三个来源组的加入顺序求平均，分配乘法交互项。",
      [...head, "数据库", "论文", "迁移和代理", "合计"],
      rows.map((v) => [
        ...key(v),
        v.x.shares.db,
        v.x.shares.paper,
        v.x.shares.transfer,
        null,
      ]),
      [...width, 17, 17, 19, 17],
      metrics(4, 7, pct),
      7,
      (i) => "=SUM(F" + i + ":H" + i + ")",
    ],
    [
      "参数贡献",
      "E4 参数级 Shapley 方差份额",
      "共享因子单列。资本贡献包含随其变化的固定费用。空白表示该项不适用。",
      [...head, ...dims.map((k) => data.labels[k]), "共享因子", "合计"],
      rows.map((v) => [
        ...key(v),
        ...[...dims, "shared"].map((k) => v.x.drivers[k] ?? null),
        null,
      ]),
      [...width, 15, 15, 14, 14, 14, 15, 15, 15],
      metrics(4, 11, pct),
      11,
      (i) => "=SUM(F" + i + ":L" + i + ")",
    ],
    [
      "参数分布",
      "E4 输入的抽样分布",
      "金额和单价均为美元口径。固定费用包括资本关联项。",
      [...head, "参数", "单位", "均值", "标准差", "P5", "P50", "P95"],
      params.map(({ row, p }) => [
        ...key(row),
        data.labels[p.key],
        p.unit,
        p.sample.mean,
        p.sample.std,
        p.sample.p05,
        p.sample.p50,
        p.sample.p95,
      ]),
      [...width, 15, 15, 23, 23, 23, 23, 23],
      metrics(6, 10, price),
    ],
  ],
  parameter_mapping: [
    [
      "参数换算",
      "论文基准与 2024 年情景的换算",
      "A1 直接匹配，A2 档位或规格代理，B1 地区代理，C 论文迁移。差额为目标值减论文值。",
      [
        ...head,
        "参数",
        "单位",
        "类别",
        "论文基准",
        "情景基准",
        "差额",
        "来源地区",
      ],
      params.map(({ row, p }) => [
        ...key(row),
        data.labels[p.key],
        p.unit,
        p.match,
        p.original,
        p.value,
        null,
        p.origin,
      ]),
      [...width, 16, 14, 10, 23, 23, 23, 15],
      metrics(7, 9, price),
      9,
      (i) => "=J" + i + "-I" + i,
    ],
    [
      "来源记录",
      "逐项价格证据",
      "D01 表示来自论文。库内数据保留原始工作表和单元格。",
      [...head, "参数", "档位或规格", "位置", "处理依据", "来源"],
      params.map(({ row, p }) => [
        ...key(row),
        data.labels[p.key],
        p.variant || "—",
        p.cell ? p.sheet + "!" + p.cell : "论文",
        [p.reason, p.proxy?.advice?.reason].filter(Boolean).join("。"),
        p.source,
      ]),
      [...width, 16, 36, 27, 58, 65],
      {},
    ],
  ],
};
if (data.counts.exploratory !== undefined) {
  files.parameter_mapping.push([
    "代理校准",
    data.year + " 年同年代理与误差校准",
    "电价档位和中位价用留一法。单地区代理的误差取池内地区对的离散度。模型建议均待复核。",
    [
      "代码",
      "地区",
      "参数",
      "方法",
      "原始价格 ID",
      "修正系数",
      "对数 RMSE",
      "模型建议",
      "校准样本数",
    ],
    params
      .filter(({ row, p }) => row.x.route === "GAP" && p.proxy)
      .map(({ row, p }) => [
        row.r.id,
        row.r.name,
        data.labels[p.key],
        {
          donor: "单地区",
          median: "中位数",
          band: "档位修正",
          paper: "论文迁移",
        }[p.proxy.method],
        p.proxy.source_ids?.join(" / ") ?? "D01",
        p.proxy.factor ?? null,
        p.proxy.calibration?.rmse_log ?? "无法校准",
        p.proxy.advice?.model ?? "本地规则",
        p.proxy.calibration?.status === "constant"
          ? null
          : (p.proxy.calibration?.n ?? null),
      ]),
    [15, 19, 16, 16, 48, 15, 16, 20, 16],
    { 5: price, 6: price, 8: "0" },
  ]);
}
return files;
}
function analysisFiles(){
 const start=(r,x)=>[r.id,r.name,status(x),x.route]
 const mapped=fn=>rows.flatMap(({r,x})=>fn(r,x).map(a=>[...start(r,x),...a]))
 const sheet=(name,note,labels,values,widths,formats={})=>[name,data.paper+" "+data.year+" 年"+name,note,[...head,...labels],values,[...width,...widths],formats]
 const source="运行 "+data.run+"，证据等级 "+data.grade+"。"+(data.rank?"":"仅供分路线查看，不提供排名。")
 const all=mapped((r,x)=>Object.entries(x.stats).map(([e,s])=>[e,s.n,s.mean,s.p05,s.p50,s.p95,s.std,s.cv]))
 const pairs=valid.flatMap(r=>r.comparisons.flatMap(p=>Object.entries(p.stats).map(([e,s])=>[r.id,r.name,p.a,p.b,e,s.p05,s.p50,s.p95,s.probability,s.ties])))
 const splits=mapped((r,x)=>Object.entries(x.cost).map(([k,v])=>[k,v]))
 const params=mapped((r,x)=>x.params.map(m=>[m.key,m.match,m.original,m.original_unit,m.value,m.unit,m.audit?.price_id??"",m.reason,m.warning??""]))
 const drivers=mapped((r,x)=>Object.entries(x.drivers).map(([k,v])=>[k,v,x.attribution.standard_errors?.drivers[k]??null]))
 return {
 lcop_comparison:[
 sheet("成本区间",source,["实验","样本量","均值","P5","P50","P95","标准差","CV"],all,[11,12,16,16,16,16,16,13],{5:"0",...metrics(6,10,cost),11:pct}),
 sheet("成本构成","E0 折现成本（USD/t 主产品），收益抵扣为负值。",["分项","USD/t"],splits,[42,18],{5:cost}),
 ...(pairs.length?[["配对差","同地区配对成本差","B 减 A，正值表示 A 成本更低。金额按 USD/t 主产品计。",["地区代码","地区","路线 A","路线 B","实验","P5","P50","P95","A 较低概率","平局次数"],pairs,[15,20,19,19,12,16,16,16,17,14],{...metrics(5,7,cost),8:pct,9:"0"}]]:[])],
 economic_coverage:[sheet("费用来源","分母为抵扣前已建模正成本。缺失费用单列。",["当地直接","规格代理","地区代理","论文迁移","未分配","异常报价数"],mapped((r,x)=>[["local","spec","donor","paper","unassigned"].map(k=>x.coverage[k]??null).concat(x.params.filter(m=>m.warning).length)]),[15,15,15,15,15,16],{...metrics(4,8,pct),9:"0"}),
 ["证据缺口","待核查项目",source,["类别","论文记录"],[...data.notes.map(v=>["适用范围",v]),...data.gaps.map(g=>["原始缺口",typeof g==="string"?g:JSON.stringify(g)])],[20,110],{}]],
 uncertainty_analysis:[sheet("方差来源","E4 方差贡献。零方差或估计未收敛时保留空白。",["库价","论文","迁移与代理","计算方法","未发布原因"],mapped((r,x)=>[[...["db","paper","transfer"].map(k=>Object.keys(x.shares).length?x.shares[k]??0:null),x.attribution.method,x.attribution.reason??""]]),[16,16,18,26,36],metrics(4,6,pct)),
 ...(drivers.length?[sheet("参数贡献","E4 共享误差单列。解析法无需估计标准误。",["参数","贡献率","标准误"],drivers,[44,16,16],{5:pct,6:pct})]:[])],
 parameter_mapping:[sheet("参数映射",source,["经济参数","匹配","原值","原单位","目标值","目标单位","价格记录","依据","报价警告"],params,[36,10,21,20,21,20,38,61,42],{6:price,8:price})]
 }
}
const files=data.analysis_id?analysisFiles():legacyFiles();
const family = "Helvetica Neue";
for (const [file, list] of Object.entries(files)) {
  const book = Workbook.create();
  const checks = [];
  for (const [
    name,
    title,
    note,
    headers,
    values,
    widths,
    formats,
    formulaCol,
    formula,
  ] of list) {
    const s = book.worksheets.add(name);
    const n = headers.length,
      last = String.fromCharCode(65 + n);
    const block = (row, col, h, w) =>
      s.getRangeByIndexes(row - 1, col - 1, h, w);
    s.showGridLines = false;
    s.getRange("A1").format.columnWidth = 2.83203125;
    widths.forEach((w, j) => (block(2, j + 2, 1, 1).format.columnWidth = w));
    block(2, 2, values.length + 5, n).format.font = {
      name: family,
      size: 10,
      color: "#233B50",
    };
    block(2, 2, values.length + 5, n).format.verticalAlignment = "center";
    s.getRange("B2:B3").values = [
      [title.replace("2024", String(data.year))],
      [name],
    ];
    block(2, 2, 1, n).format.borders = {
      bottom: { style: "thin", color: "#91B6C6" },
    };
    block(2, 2, 1, n).format.rowHeight = 23;
    s.getRange("B2").format.font = {
      name: family,
      size: 14,
      bold: true,
      color: "#233B50",
    };
    s.getRange("B5").values = [[note]];
    s.getRange("B5").format.font = {
      name: family,
      size: 10,
      italic: true,
      color: "#336B87",
    };
    s.getRange("B5").format.rowHeight = 21;
    const hdr = block(6, 2, 1, n);
    hdr.values = [headers];
    hdr.format = {
      fill: "#F2F2F2",
      font: { name: family, size: 10, bold: true, color: "#233B50" },
      horizontalAlignment: "center",
      verticalAlignment: "center",
      rowHeight: 14,
    };
    const body = block(7, 2, values.length, n);
    body.values = values;
    body.format.rowHeight = 14;
    if (formula) {
      const cells = block(7, formulaCol + 2, values.length, 1);
      cells.formulas = values.map((_, i) => [formula(i + 7)]);
      cells.format.font = { name: family, size: 10, color: "#000000" };
    }
    for (const [j, f] of Object.entries(formats)) {
      if (!f) continue;
      const col = block(7, Number(j) + 2, values.length, 1);
      col.setNumberFormat(f);
      col.format.horizontalAlignment = "right";
    }
    for (const [i, line] of values.entries()) {
      if (i % 2 === 0) block(7 + i, 2, 1, n).format.fill = "#F1F6FA";
      if (line.includes("E4 综合"))
        block(7 + i, 2, 1, n).format.fill = "#D9EBF1";
      const lines = Math.max(
        ...line.map((v, j) =>
          typeof v === "string"
            ? Math.ceil(
                [...v].reduce(
                  (t, c) => t + (c.charCodeAt(0) > 255 ? 2.2 : 1.1),
                  0,
                ) /
                  (widths[j] - 2),
              )
            : 1,
        ),
      );
      if (lines > 1) {
        block(7 + i, 2, 1, n).format.wrapText = true;
        block(7 + i, 2, 1, n).format.rowHeight = lines * 16;
      }
    }
    if (values.length > 12 || n > 8) {
      s.freezePanes.freezeRows(6);
      s.freezePanes.freezeColumns(3);
    }
    checks.push({ name, last, rows: values.length });
  }
  book.recalculate();
  const errors = await book.inspect({
    kind: "match",
    searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!",
    options: { useRegex: true, maxResults: 20 },
  });
  console.log(file, errors.ndjson);
  for (const { name, last, rows } of checks) {
    const preview = await book.render({
      sheetName: name,
      range: "A1:" + last + Math.min(11, 6 + rows),
      format: "png",
      scale: 1,
    });
    await fs.writeFile(
      name + ".png",
      new Uint8Array(await preview.arrayBuffer()),
    );
    console.log(
      (
        await book.inspect({
          kind: "region",
          sheetId: name,
          range: "B6:" + last + "7",
          maxChars: 310,
        })
      ).ndjson,
    );
  }
  const xlsx = await SpreadsheetFile.exportXlsx(book);
  await xlsx.save(file + ".xlsx");
  tables.push({ file, checks });
}
await fs.writeFile("tables.json", JSON.stringify(tables));
