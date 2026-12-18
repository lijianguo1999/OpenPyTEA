import { JSDOM } from "jsdom";
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import { resolve } from "node:path";
const html = readFileSync("dist/index.html", "utf8");
const { window: w } = new JSDOM(html, {
  url: "http://127.0.0.1:5180/" + (process.env.DIRECT_SCENARIOS ? "#scenarios" : ""),
  pretendToBeVisual: true,
});
for (const key of [
  "document",
  "window",
  "localStorage",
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
])
  globalThis[key] = w[key];
w.matchMedia = () => ({ matches: false });
w.HTMLDialogElement.prototype.showModal = function () {
  this.open = true;
};
w.HTMLDialogElement.prototype.close = function () {
  this.open = false;
};
let file;
w.HTMLAnchorElement.prototype.click = function () {
  file = this.href;
};
const fetchApi = fetch;
globalThis.fetch = async (url, ...args) =>
  url === "/api/scenarios"
    ? new Response(JSON.stringify({ scenarios: [] }))
    : String(url).startsWith("/api/")
      ? new Response(
          JSON.stringify(
            url === "/api/project"
              ? {
                  meta: { name: "Empty project", created: "2026", description: "", user: "" },
                  plants: [],
                  active_plant_id: "",
                }
              : [],
          ),
        )
      : fetchApi(url, ...args);
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const el = (s) => {
  let a = document.querySelector(s);
  assert(a, s);
  return a;
};
const click = async (name, where = "body") => {
  const b = [...el(where).querySelectorAll("button, summary")].find(
    (e) => e.textContent.trim() === name || e.getAttribute("aria-label") === name,
  );
  assert(b, name + " --- " + document.body.textContent.slice(0, 300));
  assert(!b.disabled, name + " disabled");
  b.click();
  await wait(35);
};
const fill = async (s, v) => {
  const f = el(s);
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(f), "value").set.call(f, v);
  f.dispatchEvent(new w.Event("input", { bubbles: true }));
  f.dispatchEvent(new w.Event("change", { bubbles: true }));
  await wait(30);
};
const has = (t) => assert(document.body.textContent.includes(t), t + " not seen");
await import(resolve("dist" + html.match(/src="(.*?\.js)"/)[1]));
await wait(220);
if (process.env.DIRECT_SCENARIOS) {
  await click("Load BREX wet example");
  has("2 route–scenario combinations");
  has("Assumed 50% black mass yield");
  await click("← Project");
  await click("Economic scenarios");
  await click("Load D01 example");
  has("6 route–scenario combinations");
  assert(![...document.querySelectorAll("button")].find((b) => b.textContent === "Run LCOP").disabled);
  await click("← Project");
  has("Project Details");
  console.log("PASS: direct scenario link, D01, six combinations and return.");
  w.close();
  process.exit(0);
}
await click("Get Started →");
await wait(200);
has("Project Details");
assert.equal(document.querySelectorAll(".tabs .tab").length, 7);
await click("Economic scenarios");
await click("Load D01 example");
has("6 route–scenario combinations");
await click("← Project");
await click("Import cases from a paper →");
await click("View prompt");
has("完整工厂");
await click("Close");
await click("View JSON template");
has("Water Electrolysis");
await click("Close");
await click("Use BREX example →");
await click("Start extraction");
await wait(650);
has("3 route families");
await click("Why 3 families?");
has("Black mass");
await click("Set interest rate to 8%");
has("3 proposed changes");
await click("Reject");
has("10%");
await click("Use 8000 hours");
has("6 proposed changes");
await click("Accept");
has("91.324");
await click("Edit Interest rate");
await fill(".paper-edit input", "7");
await click("Review");
await click("Accept");
has("7%");
await click("Changes");
await click("Restore v2");
await click("Accept");
has("10%");
await click("JSON", ".paper-tabs");
await fill(".paper-code", "{");
await click("Review JSON changes");
el("[role=alert]");
await click("Reset editor");
await click("Add to project");
assert.equal(document.querySelectorAll("dialog input:disabled").length, 3);
await click("Close");
await click("Export JSON");
const project = await (await fetchApi(file)).json();
assert.equal(project.plants.length, 3);
assert(Math.abs(project.plants[0].plant.variable_opex_inputs.battery_packs.consumption - 30000) < 1e-8);
await click("Save as…");
await fill('dialog input[aria-label="Method name"]', "custom rules");
await click("Save method");
await click("My Prompts›");
await click("custom rules", "dialog");
await click("Use in new extraction");
assert.equal(el("#paper-method").selectedOptions[0].textContent, "Prompt · custom rules");
await click("← Project");
has("Project Details");
await click("Import cases from a paper →");
el(".paper-history button").click();
await wait(50);
has("v4");
await fill('[aria-label="Message"]', "将利率改为 8%");
await click("Send");
has("3 proposed changes");
await click("Accept");
has("8%");
await click("Source", ".paper-tabs");
await click("Page 19");
assert(el("iframe").src.endsWith("#page=19"));
await click("Save as…");
await fill('dialog input[aria-label="Method name"]', "demo skill");
await fill("dialog select", "Skill");
await click("Save method");
await click("My Skills›");
await click("demo skill", "dialog");
await click("Use in new extraction");
assert.equal(el("#paper-method").selectedOptions[0].textContent, "Skill · demo skill");
const source = new File(["# Local paper"], "local.md", { type: "text/markdown" });
const input = el('.paper input[type="file"]');
Object.defineProperty(input, "files", { value: [source] });
input.dispatchEvent(new w.Event("change", { bubbles: true }));
await wait(50);
await click("Start manual draft");
await wait(650);
has("Untitled route");
await click("Source", ".paper-tabs");
has("# Local paper");
await click("JSON", ".paper-tabs");
assert(!el(".paper-code").value.includes("battery_packs"));
await fill(".paper-code", readFileSync("src/paper/data/template.json", "utf8"));
await click("Review JSON changes");
await click("Accept");
await click("Add to project");
assert.equal(document.querySelectorAll("dialog input[type=checkbox]:enabled").length, 3);
await click("Close");
await click("Hide sidebar");
assert.equal(document.querySelector(".paper-side"), null);
await click("Show sidebar");
el(".btn-theme").click();
await wait(50);
assert.equal(document.documentElement.dataset.theme, "dark");
console.log(
  "PASS: shell, template, sample, multi-turn chat, review, reject, accept, parameter edit, restore, invalid JSON, incomplete import guard, export, method reuse, navigation, persistence, Chinese change, citation, skill, manual file, template paste, theme.",
);
// Exercise the server-backed workflow separately from the local demonstration.
await click("← Project");
let remote, personal;
const baseMethod = { name: "Platform prompt", kind: "Prompt", text: "Keep sources.", id: "default" };
const fixture = JSON.parse(readFileSync("src/paper/data/template.json", "utf8"));
const revision = {
  id: "one",
  title: "Accepted route",
  project: fixture,
  report: "Extraction notes",
  provenance: [
    {
      type: "reported",
      page: 3,
      path: "/plants/0/plant/interest_rate",
      quote: "rate of 9%",
      value: 0.09,
    },
  ],
};
const json = (data) => new Response(JSON.stringify(data));
const offline = globalThis.fetch;
globalThis.fetch = async (url, init = {}) => {
  if (!url.startsWith("/api/extractions") && !url.startsWith("/api/methods")) return offline(url, init);
  assert.equal(init.headers["X-OpenPyTEA"], "paper");
  if (init.method === "GET")
    return json(
      url === "/api/extractions"
        ? {
            tasks: remote ? [remote] : [],
            methods: personal ? [personal] : [],
            template: baseMethod,
            codex: true,
          }
        : remote,
    );
  if (url === "/api/extractions") {
    assert.equal(init.body.get("file").name, "live.md");
    assert.equal(init.body.get("mode"), "cooperative");
    assert(!init.body.has("web"));
    remote = {
      id: "live",
      file: "live.md",
      remote: true,
      mode: "cooperative",
      created: Date.now(),
      method: baseMethod,
      versions: [],
      messages: [{ text: "Choose boundary" }],
      status: "waiting",
      question: { text: "Choose boundary", id: "q1", options: ["Full plants"] },
      rev: 3,
      files: [{ id: "doc", name: "live.md", pdf: false }],
    };
    return json(remote);
  }
  const body = JSON.parse(init.body);
  if (url === "/api/methods") {
    personal = { ...body, id: "custom" };
    return json(personal);
  }
  assert.equal(body.rev, remote.rev);
  if (body.op === "generate") return json({ text: "Retain evidence when converting units." });
  if (body.op === "validate") {
    assert.deepEqual(body.selected, [0]);
    return json({ calculated: true });
  }
  if (body.op === "message") {
    assert.equal(body.ref, "q1");
    assert.equal(body.text, "Full plants");
    remote = { ...remote, question: undefined, versions: [revision], status: "ready" };
  } else if (body.op === "edit") {
    remote = {
      ...remote,
      proposal: { ...revision, project: body.project, id: "candidate" },
      status: "review",
    };
  } else if (body.op === "accept") {
    assert.equal(body.ref, "candidate");
    remote = {
      ...remote,
      versions: [...remote.versions, remote.proposal],
      proposal: undefined,
      status: "ready",
    };
  } else throw Error("unexpected action");
  remote.rev++;
  return json(remote);
};
await click("Import cases from a paper →");
el("#paper-mode");
const uploader = el('.paper input[type="file"]');
Object.defineProperty(uploader, "files", { value: [new File(["Paper"], "live.md")] });
uploader.dispatchEvent(new w.Event("change", { bubbles: true }));
await wait(40);
await click("Start extraction");
has("Choose boundary");
await click("Full plants");
await click("Evidence", ".paper-tabs");
has("rate of 9%");
await click("Missing inputs", ".paper-tabs");
has("Extraction notes");
await click("Parameters", ".paper-tabs");
await click("Edit Interest rate");
await fill(".paper-edit input", "8");
await click("Review");
await click("Accept");
has("8%");
await click("Export JSON");
assert.equal((await (await fetchApi(file)).json()).plants[0].plant.interest_rate, 0.08);
await click("Add to project");
el("dialog input[type=checkbox]").click();
await wait(40);
await click("Validate without importing");
has("passed the OpenPyTEA calculation check");
await click("Close");
await click("Save as…");
await fill('dialog input[aria-label="Method name"]', "Site rules");
await click("Draft rules from conversation");
await click("Save method");
assert(personal.text.includes("Retain evidence"));
assert(!localStorage.getItem("openpytea.paper.v1").includes("live.md"));
await click("← Project");
await click("Import cases from a paper →");
el(".paper-history button").click();
await wait(45);
has("v2");
console.log(
  "PASS: backend upload, confirmation, evidence, revision, validation, export, rule draft, history and local isolation.",
);

const paperApi = globalThis.fetch;
let blocked = true,
  submitted = 0;
const row = {
  route: "Plasma",
  scenario: { id: "demo", region: "Contract", year: 2024 },
  product: "CO",
  unit: "USD/kg",
  notes: [],
  gaps: [],
  decisions: [],
  coverage: { known_nonnegative_items: 4, total_items: 4, database_share_of_known: 0.67 },
};
globalThis.fetch = async (url, init = {}) => {
  if (url === "/api/scenarios") return json({ scenarios: [] });
  if (url === "/api/scenario-runs" && init.method === "GET") return json([]);
  if (url === "/api/scenarios/resolve" || url === "/api/scenario-runs") {
    const batch = JSON.parse(init.body);
    assert.equal(batch.paper_id, remote.id);
    assert.equal(batch.version_id, remote.versions.at(-1).id);
    assert.equal(batch.scenarios[0].id, "custom");
    if (url.endsWith("resolve"))
      return json({
        status: "preview",
        rows: blocked
          ? [{ ...row, gaps: ["Main product and production", "Equipment or usable capital basis"] }]
          : [row],
      });
    submitted++;
    return json({
      id: "run1",
      status: "completed",
      rows: [{ ...row, status: "completed", result: { lcop: 0.75788 } }],
    });
  }
  return paperApi(url, init);
};
await click("Apply scenarios →");
await fill('[aria-label="Region and year"]', "custom");
await click("Add");
await click("Run LCOP");
has("Calculation blocked");
has("0 / 1 ready");
assert.equal(submitted, 0);
blocked = false;
await click("Review inputs");
has("Matching review");
has("67.0%");
await click("Run LCOP");
has("0.75788");
assert(el(".scenario a").href.endsWith("/api/scenario-runs/run1/export"));
await click("← Paper extraction");
has("v2");
console.log("PASS: scenario version, review, LCOP, coverage, export and return to chat.");
w.close();
