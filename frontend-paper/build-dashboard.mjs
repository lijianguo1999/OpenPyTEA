import { build } from "vite";
import react from "@vitejs/plugin-react";
import fs from "node:fs/promises";
const year = process.env.D01_YEAR;
if (year && !/^202[1-4]$/.test(year)) throw new Error("Invalid year");
const dir = process.argv[2] || (year
  ? "../outputs/scenario-uq-annual/D01/" + year
  : "../outputs/scenario-uq-batch/D01/2024");
const data = await fs.readFile(dir + "/data/dashboard_data.json", "utf8");
const filesToEmbed = [
  "report.md",
  "methodology.md",
  ...[
    "economic_coverage",
    "lcop_comparison",
    "uncertainty_analysis",
    "parameter_mapping",
  ].map((k) => "excel/" + k + ".xlsx"),
];
const downloads = {};
for (const file of filesToEmbed) {
  const key = file.split("/").at(-1).split(".")[0];
  downloads[key] =
    "data:application/octet-stream;base64," +
    (await fs.readFile(dir + "/" + file)).toString("base64");
}
const output = await build({
  configFile: false,
  plugins: [react()],
  define: { "process.env.NODE_ENV": '"production"' },
  build: {
    write: false,
    lib: {
      entry: "src/batch/standalone.tsx",
      formats: ["iife"],
      name: "BatchDashboard",
    },
    cssCodeSplit: false,
  },
});
const files = [output].flat().flatMap((x) => x.output);
const js = files.find((f) => f.type === "chunk").code;
const css = files.find((f) => f.fileName.endsWith(".css")).source;
const html =
  '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>区域生产成本分析</title><style>' +
  css +
  '</style><div id="root"></div><script type="application/json" id="downloads">' +
  JSON.stringify(downloads) +
  '</script><script type="application/json" id="batch-data">' +
  data.replaceAll("<", "\\u003c") +
  "</script><script>" +
  js.replace(/<\/script/gi, "<\\/script") +
  "</script></html>";
await fs.writeFile(dir + "/dashboard.html", html);
