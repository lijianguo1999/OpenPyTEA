// Exercise the production React bundle with in-memory paper and batch APIs.
import { JSDOM } from "jsdom";
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import { resolve } from "node:path";

const html = readFileSync("dist/index.html", "utf8");
const { window: w } = new JSDOM(html, { url: "http://127.0.0.1:5191/", pretendToBeVisual: true });
for (const key of [
  "document",
  "window",
  "localStorage",
  "location",
  "history",
  "sessionStorage",
  "HTMLElement",
  "HTMLInputElement",
  "MutationObserver",
  "Node",
  "Event",
  "CustomEvent",
  "Element",
  "requestAnimationFrame",
  "cancelAnimationFrame",
  "DOMParser",
  "getComputedStyle",
  "SVGElement",
]) {
  globalThis[key] = w[key];
}
w.matchMedia = () => ({ matches: false });
new MutationObserver((records) => {
  for (const r of records)
    for (const n of r.addedNodes) {
      if (n.tagName === "LINK") n.dispatchEvent(new Event("load"));
    }
}).observe(document.head, { childList: true });

const project = JSON.parse(readFileSync("src/paper/data/project.json"));
const total = "reported_variable_opex_EUR_per_operating_day";
const residual = "unallocated_VCP_EUR";
const plant = project.plants[0].plant;
plant.currency = "EUR";
plant.plant_products.CO2_emissions_allowance_kg = { production: 411000, price: 0.01 };
plant.variable_opex_inputs = {
  [total]: { consumption: 1, price: 201150 },
  [residual]: { consumption: 1411.22, price: 1 },
  electricity_kWh: { consumption: 240, price: 0.08 },
};
project.plants[1].plant.variable_opex_inputs = { [total]: { consumption: 1, price: 180000 } };
const template = { name: "Test", id: "default", text: "", kind: "Prompt" };
const version = {
  economic_evidence: {
    routes: [
      {
        name: project.plants[1].name,
        coverage: {
          electricity: { status: "included_in_total", basis: "表 4 电解功率 129420 kW，须核对净购电量。" },
        },
      },
    ],
  },
  id: "a",
  title: "Original",
  project,
  validation: { structure: true, calculated: true, gaps: [] },
};
const task = {
  id: "test",
  remote: true,
  status: "completed",
  rev: 1,
  file: "test.pdf",
  created: 1,
  method: template,
  messages: [],
  files: [],
  versions: [version],
  instructions: "",
};
const row = { route: 0, op: "add", key: "CO2_kg", value: 0.255, consumption: 423600, mode: "fixed" };
const review = {
  changes: [
    { ...row, before: null, after: { price: row.value, consumption: row.consumption }, unit: "EUR/kg" },
  ],
  costs: [{ route: 0, before: 100, after: 120, delta: 20, currency: "EUR" }],
  aggregates: ["variable_cost_year"],
  credits: [{ route: 0, key: "allowance_kg", price: 0.01, production: 1 }],
  split: false,
  modes: { 0: { CO2_kg: "fixed" } },
};
const calls = [];
const json = (data) => new Response(JSON.stringify(data));
globalThis.fetch = async (url, opts = {}) => {
  const body = opts.body && JSON.parse(opts.body);
  if (url === "/api/project")
    return json({ meta: { name: "Empty project" }, plants: [], active_plant_id: "" });
  if (url === "/api/paper-projects") return json({ template, tasks: [task], methods: [], codex: true });
  if (url === "/api/paper-projects/test") return json(task);
  if (url.endsWith("/assistant/messages")) return json({ messages: [] });
  if (url.endsWith("/actions")) {
    calls.push(body);
    if (body.op === "scenario_draft")
      return json({
        changes: body.text.includes("汇总费用")
          ? [{ ...row, op: "edit", key: total, mode: "regional", consumption: 1, value: 180000 }]
          : [row],
      });
    if (body.op === "scenario_preview") return json(review);
    if (body.op === "scenario") {
      task.rev++;
      task.versions.push({
        ...version,
        id: "b",
        title: "Scenario",
        validation: {
          ...version.validation,
          scenario: { ...body.scenario, ...review },
        },
      });
      return json(task);
    }
  }
  if (url.includes("/regional-tea/analyses?paper=")) return json([]);
  if (url.endsWith("/batches/preflight"))
    return json({
      paper: "paper-test-" + body.version_id,
      years: body.years,
      ready: true,
      variation: body.years.map((year) => ({
        year,
        groups: body.version_id === "a" ? 82 : 1,
        regions: 82,
        level: body.version_id === "a" ? "full" : "none",
        routes: [{ route: "R01", groups: 1 }],
      })),
      region_counts: { 2024: 82 },
      profile: {},
      errors: [],
      economic_mapping: {
        items: [],
        api_suggested: 0,
        paper_fallback: 0,
        paper_migration: 0,
        quote_coverage: 1,
        modeled_quote_coverage: 1,
      },
    });
  if (url.endsWith("/batches")) {
    calls.push(body);
    return new Response(JSON.stringify({ detail: "Mock launch" }), { status: 409 });
  }
  return json([]);
};
const wait = (ms) => new Promise((done) => setTimeout(done, ms));
function el(selector) {
  const element = document.querySelector(selector);
  assert(element, selector + " missing " + document.body.textContent.slice(0, 300));
  return element;
}
async function click(selector) {
  const button = el(selector);
  assert(!button.disabled, selector + " disabled");
  button.click();
  await wait(55);
}
async function fill(selector, value) {
  const input = el(selector);
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input), "value").set.call(input, value);
  input.dispatchEvent(new w.Event("input", { bubbles: true }));
  input.dispatchEvent(new w.Event("change", { bubbles: true }));
  await wait(30);
}

await import(resolve("dist" + html.match(/src="(.*?\.js)"/)[1]));
await wait(350);
const start = [...document.querySelectorAll("button")].find((e) => /Get Started|开始使用/.test(e.textContent));
assert(start, document.body.textContent.slice(0, 250));
start.click();
await wait(200);
await click(".paper-entry-action");
await click(".paper-history .paper-item");
assert(!document.querySelector(".paper-countdown"));
assert.match(el(".ps-evidence").textContent, /3,106,080 kWh/);
await click(".ps-evidence summary");
await click(".ps-evidence button");
assert.equal(el(".ps-change input").value, "electricity_kWh");
assert.equal(el(".ps-change option[value=regional]").selected, true);
await click(".ps-editor .paper-head button");
await click(".paper-results .paper-head .btn-primary");
assert(!document.querySelector(".paper-countdown"));
const param = ".ps-change .ps-pair select:last-child";
const chooseInput = ".ps-change .ps-pair label:nth-child(2) select";
const regional = '.ps-change option[value="regional"]';
assert.match(el(".ps-change").textContent, /汇总费用（EUR\/运行日）/);
assert.equal(el(".ps-change input").value, "201150");
assert(!document.querySelector(regional));
await fill(chooseInput, residual);
assert.equal(el(".ps-change input").value, "1411.22");
assert(!document.querySelector(regional));
await fill(chooseInput, "electricity_kWh");
assert(el(".ps-change option[value=original]").selected);
el(regional);
await fill(chooseInput, total);
await click(".ps-charge button");
assert.equal(el(param).value, "add");
assert.equal(el(".ps-change input").value, "CO2_kg");
assert.equal(el('.ps-change input[type="number"]').value, "");
assert.equal(document.querySelectorAll(".ps-change").length, 1);
assert(el(regional).selected);
await click(".ps-editor .paper-head button");
assert(!document.querySelector(".paper-countdown"));
assert.equal(calls.length, 0);
await fill(".paper-input textarea", "将汇总费用调整为地区价格");
await click(".ps-suggest");
assert(el(".ps-footer .btn-primary").disabled);
el(".ps-charge [role=alert]");
await click(".ps-charge button");
await click(".ps-charge button");
assert.equal(document.querySelectorAll(".ps-change").length, 2);
await fill('.ps-change + .ps-change input[placeholder="请填写日用量"]', "423600");
await fill('.ps-change + .ps-change .ps-pair label:nth-child(2) input[type="number"]', "0.255");
await fill(".ps-change + .ps-change > label:last-child select", "regional");
await click(".ps-footer .btn-primary");
assert.deepEqual(
  calls[1].scenario.changes.map((c) => [c.key, c.mode, c.consumption, c.value]),
  [
    [total, "fixed", 1, 180000],
    ["CO2_kg", "regional", 423600, 0.255],
  ],
);
await click(".ps-editor .paper-head button");
calls.length = 0;
await fill(".paper-input textarea", "新增外购 CO₂ 0.255 EUR/kg，用量 17650 kg/h");
await click(".ps-suggest");
assert.equal(el(".ps-change input").value, "CO2_kg");
await click(".ps-footer .btn-primary");
assert.match(el(".ps-cost").textContent, /100 → 120/);
assert(el(".ps-footer .btn-primary").disabled);
await click(".ps-risk input");
assert(el(".ps-footer .btn-primary").disabled);
await click(".ps-risk + .ps-risk input");
await click(".ps-footer .btn-primary");
assert.deepEqual(
  calls.map((c) => c.op),
  ["scenario_draft", "scenario_preview", "scenario"],
);
assert.deepEqual(calls[2].review, review);
assert.equal(calls[2].scenario.retain_credit, true);
assert.equal(calls[2].scenario.overlap, "additional");
assert(!document.querySelector(".paper-countdown"));
el(".ps-version");
assert.match(el(".paper-topbar-action").textContent, /自动区域分析/);
assert(!el(".paper-topbar-action").disabled);
await click(".paper-topbar-action");
assert.equal(document.querySelector(".lcop-path strong")?.textContent, "设置");
assert.match(document.body.textContent, /批量 LCOP 设置/);
assert.match(el(".ps-none").textContent, /无地区报价差异/);
assert.equal(calls.length, 3);
await click(".ps-consent input");
await click(".lcop-actions .btn-primary");
assert.equal(calls[3].acknowledge_uniform, true);
assert.equal(calls[3].version_id, "b");
assert.equal(calls[3].samples, 2000);
console.log("PASS scenario review, separate batch setup, explicit submission and consent");
w.close();
process.exit(0);
