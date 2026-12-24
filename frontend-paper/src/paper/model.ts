import type { ScenarioReview } from "./scenario";
import sample from "./data/project.json";
import template from "./data/template.json";
import prompt from "./data/paper_to_project.md?raw";

export const sampleFile = "ssrn-7757180.pdf";
export const sampleUrl = "/paper/" + sampleFile;
export const platform = { name: "Tea Audit Agent default", kind: "Prompt", text: prompt, id: "default" };
export const schema = JSON.stringify(template, null, 2);
export type Method = typeof platform;
type Scalar = string | number | null;
type Stream = Record<string, Scalar | Record<string, Scalar>>;
export type Plant = {
  name: string;
  equipment: Record<string, unknown>[];
  plant: {
    plant_name: string;
    currency?: string;
    country?: string | null;
    region?: string | null;
    process_type?: string | null;
    operator_hourly_rate?: { rate?: number | null } | null;
    tax_rate: number | null;
    interest_rate: number | null;
    plant_utilization: number | null;
    project_lifetime: number | null;
    operators_hired?: number | null;
    plant_products: Record<string, Stream>;
    variable_opex_inputs: Record<string, Stream>;
  };
};
export type Project = Omit<typeof sample, "plants"> & { plants: Plant[] };
export type Evidence = {
  path: string;
  type: string;
  value: unknown;
  page?: number;
  quote?: string;
  basis?: string;
  url?: string;
};
export type Version = {
  economic_evidence?: {
    routes: {name: string; coverage?: Record<string, {status: string; basis: string}>}[];
  };
  id?: string;
  report?: string;
  scenario_settings?: unknown;
  provenance?: Evidence[];
  estimated?: boolean;
  validation?: {
    scenario?: ScenarioReview & { base: string; name: string; basis: string; overlap?: string };
    gaps: string[];
    structure: boolean;
    calculated?: boolean;
    base_trials?: { name: string; lcop: number; product: string; currency: string }[];
    economics?: {
      conversion_api?: { provider: string; model?: string; response_id?: string };
      conversion_audit?: {
        route: string;
        key: string;
        consumption: number;
        price: number;
        consumption_unit: string;
        price_override?: boolean;
        price_unit: string;
        formula: string;
        basis: string;
        validation: string;
      }[];
    };
  };
  project: Project;
  title: string;
  rule?: string;
};
export type Message = { user?: boolean; text: string };
export type RunEvent = { at: number; status?: string; progress?: string };
export type RunRecord = {
  id: string;
  status: string;
  progress?: string;
  trigger?: string;
  created: number;
  updated?: number;
  finished?: number;
  input_files?: string[];
  events: RunEvent[];
};
export interface Task {
  remote?: boolean;
  rev?: number;
  job?: string;
  status?: string;
  progress?: string;
  mode?: string;
  question?: { id: string; text: string; options: string[] };
  run_id?: string;
  runs?: RunRecord[];
  files?: { id: string; name: string; pdf: boolean }[];
  id: string;
  file: string;
  demo: boolean;
  method: Method;
  instructions: string;
  versions: Version[];
  messages: Message[];
  proposal?: Version;
  created: number;
}
export type Library = { tasks: Task[]; methods: Method[] };
export const storageKey = "openpytea.paper.v1";
export const routes = [
  {
    name: "Pretreatment + hydrometallurgy",
    count: 24,
    steps: "Battery packs → black mass → leaching → separation → recovered products",
  },
  {
    name: "Direct pyrometallurgy",
    count: 8,
    steps: "Battery packs → smelting → downstream recovery → recovered products",
  },
  {
    name: "Pretreatment + pyrometallurgy",
    count: 56,
    steps: "Battery packs → black mass → thermal treatment → downstream recovery",
  },
];
export const rules = [
  "Keep only complete plant configurations within the study boundary.",
  "Convert annual throughput to operating-day quantities and verify the annual total.",
  "Keep regional prices separate from the technical inputs.",
  "Record the source page and calculation for every derived value.",
];

export function readLibrary(): Library {
  try {
    const raw = localStorage.getItem(storageKey);
    if (raw) return JSON.parse(raw);
  } catch {
    /* Storage may be disabled in private windows. */
  }
  return { tasks: [], methods: [] };
}

export function newTask(file: string, demo: boolean, method: Method, instructions: string): Task {
  const project: Project = structuredClone(sample);
  if (!demo) {
    const entry = project.plants[0];
    entry.name = entry.plant.plant_name = "Untitled route";
    entry.plant.interest_rate = entry.plant.plant_utilization = entry.plant.project_lifetime = null;
    entry.plant.variable_opex_inputs = {};
    project.project = { name: file, description: "Manual draft" };
    project.plants = [entry];
  }
  const text = demo
    ? "The BREX study compares 3 route families. All start with battery packs. The paper reports 88 combinations but does not list each configuration. Review the missing equipment and product yields before importing."
    : "This local draft starts with one empty plant. Review the source, add parameters or paste a project in JSON. Choose Tea Audit Agent when starting a new extraction for automated processing.";
  const messages: Message[] = instructions ? [{ user: true, text: instructions }] : [];
  messages.push({ text });
  return {
    id: crypto.randomUUID(),
    file,
    demo,
    method,
    instructions,
    created: Date.now(),
    messages,
    versions: [{ project, title: demo ? "BREX extraction" : "Manual draft" }],
  };
}

export function latest(task: Task) {
  return task.versions[task.versions.length - 1];
}

export function routeFor(p: Plant) {
  return routes[sample.plants.findIndex((r) => r.name === p.name)];
}

export function missing(p: Plant): string[] {
  const c = p.plant;
  const gaps: string[] = [];
  if (!c.process_type) gaps.push("Process type");
  if (!c.country) gaps.push("Country");
  if (!c.region) gaps.push("Region");
  if (c.operator_hourly_rate?.rate == null) gaps.push("Operator hourly rate");
  if ("operators_hired" in c && c.operators_hired == null) gaps.push("Operators");
  if (!p.equipment.length) gaps.push("Equipment sizes or purchase costs");
  if (!Object.keys(c.plant_products).length) gaps.push("Saleable products and yields");
  if (!Object.keys(c.variable_opex_inputs).length) gaps.push("Operating inputs");
  for (const [group, field] of [
    [c.plant_products, "production"],
    [c.variable_opex_inputs, "consumption"],
  ] as const) {
    for (const [key, stream] of Object.entries(group)) {
      for (const k of [field, "price"]) if (stream[k] == null) gaps.push(key + " · " + k);
    }
  }
  for (const key of ["interest_rate", "project_lifetime", "plant_utilization", "tax_rate"] as const)
    if (c[key] == null) gaps.push(key.replaceAll("_", " "));
  return gaps;
}

export function pretty(value: unknown) {
  return JSON.stringify(value, null, 2);
}

export function parseProject(raw: string): Project {
  const data = JSON.parse(raw);
  const obj = (v: unknown) => v && typeof v === "object" && !Array.isArray(v);
  const hasKeys = (v: object, ref: object) =>
    obj(v) && Object.keys(v).sort().join("|") === Object.keys(ref).sort().join("|");
  if (
    !hasKeys(data, sample) ||
    !hasKeys(data.project, sample.project) ||
    !hasKeys(data.analysis, sample.analysis) ||
    !hasKeys(data.output, sample.output) ||
    !Array.isArray(data.plants) ||
    !data.plants.length ||
    !Number.isInteger(data.active_plant) ||
    data.active_plant < 0 ||
    data.active_plant >= data.plants.length
  )
    throw Error("Check the project keys and active plant against the template.");
  const names = new Set<string>();
  for (const p of data.plants) {
    if (
      !hasKeys(p, sample.plants[0]) ||
      !obj(p.plant) ||
      typeof p.name !== "string" ||
      !p.name.trim() ||
      p.plant.plant_name !== p.name ||
      names.has(p.name) ||
      !Array.isArray(p.equipment) ||
      !p.equipment.every(obj)
    )
      throw Error("Each plant needs a unique matching name and plant_name, plus an equipment list.");
    names.add(p.name);
    const allowed = new Set(template.plants.flatMap((row) => Object.keys(row.plant)));
    for (const key of [
      "production_ramp",
      "capex_ramp",
      "fixed_opex_ramp",
      "variable_opex_ramp",
      "currency",
      "working_capital",
      "fixed_capital_components",
      "fixed_opex_components",
      "fixed_opex_factors",
      "fixed_capital_factors",
      "working_weeks_per_year",
      "working_shifts_per_week",
      "operating_shifts_per_day",
      "production_type",
      "loc_factor",
      "exchange_rate",
    ])
      allowed.add(key);
    const required = Object.keys(sample.plants[0].plant).filter((key) => key !== "operators_hired");
    if (Object.keys(p.plant).some((k) => !allowed.has(k)) || required.some((k) => !(k in p.plant)))
      throw Error("Plant configuration keys must match the platform template.");

    for (const key of ["plant_products", "variable_opex_inputs"]) {
      const group = p.plant[key];
      if (!obj(group) || !Object.values(group).every(obj)) throw Error("Invalid " + key + " mapping.");
    }
    for (const { path, label, fraction, integer } of fields(p)) {
      const v = getValue(p, path);
      if (
        v != null &&
        (typeof v !== "number" ||
          !Number.isFinite(v) ||
          v < 0 ||
          (fraction && v > 1) ||
          (integer && !Number.isInteger(v)) ||
          ((path === "project_lifetime" || path === "plant_utilization") && v === 0))
      )
        throw Error("Invalid " + label + (fraction ? " (use a fraction from 0 to 1)." : "."));
    }
  }
  return data;
}

export type Field = {
  label: string;
  path: string;
  fraction?: boolean;
  integer?: boolean;
  unit?: string;
};
export function fields(entry: Plant): Field[] {
  const result: Field[] = [
    { label: "Interest rate", path: "interest_rate", fraction: true },
    { label: "Project lifetime", path: "project_lifetime", integer: true, unit: "yr" },
    { label: "Plant utilization", path: "plant_utilization", fraction: true },
    { label: "Tax rate", path: "tax_rate", fraction: true },
    { label: "Operators", path: "operators_hired", integer: true },
  ];
  for (const [group, field] of [
    ["variable_opex_inputs", "consumption"],
    ["plant_products", "production"],
  ] as const)
    for (const name of Object.keys(entry.plant[group])) {
      for (const k of [field, "price"])
        result.push({
          path: JSON.stringify([group, name, k]),
          label: name.replaceAll("_", " ") + " " + k,
          unit:
            k === "price"
              ? ""
              : name === "battery_packs"
                ? "kg/day"
                : name === "electricity"
                  ? "kWh/day"
                  : "/day",
        });
    }
  return result;
}

export function getValue(entry: Plant, path: string): number | null {
  if (!path.startsWith("[")) return ((entry.plant as Record<string, unknown>)[path] as number) ?? null;
  const [group, name, key]: ["variable_opex_inputs" | "plant_products", string, string] =
    JSON.parse(path);
  return (entry.plant[group]?.[name]?.[key] as number) ?? null;
}

export function setValue(entry: Plant, path: string, value: number | null) {
  if (!path.startsWith("[")) Object.assign(entry.plant, { [path]: value });
  else {
    const [group, name, key]: ["variable_opex_inputs" | "plant_products", string, string] =
      JSON.parse(path);
    entry.plant[group][name][key] = value;
  }
}

export function differences(
  a: unknown,
  b: unknown,
  path = "",
): { path: string; before: string; after: string }[] {
  if (a === b) return [];
  if (a && b && typeof a === "object" && typeof b === "object") {
    const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
    return [...keys].flatMap((key) =>
      differences(
        Reflect.get(a, key),
        Reflect.get(b, key),
        path + (Array.isArray(a) ? "[" + key + "]" : (path ? "." : "") + key),
      ),
    );
  }
  const show = (x: unknown) => (x === undefined ? "—" : pretty(x));
  return [{ path, before: show(a), after: show(b) }];
}

export function reply(task: Task, question: string): { text: string; version?: Version } {
  const project = structuredClone(latest(task).project);
  const zh = /[\u4e00-\u9fff]/.test(question);
  const say = (en: string, cn: string) => (zh ? cn : en);
  const hours = question.match(/([1-8][,\d]{3,4})\s*(?:hours?|h\b|小时)/i);
  const rate = question.match(/(interest|tax|利率|税率)[^\d-]{0,18}(\d+(?:\.\d+)?)\s*[%％]/i);
  const modify = /set |use |change|update|apply|设置|设为|修改|调整|改为|采用/i.test(question);
  if (modify && (hours || rate)) {
    const h = Number(hours?.[1].replace(",", ""));
    const value = hours ? h / 8760 : Number(rate?.[2]) / 100;
    if (value > 1 || value < 0 || !Number.isFinite(value))
      return { text: say("Check the supplied value.", "请检查数值范围。") };
    const key = hours ? "plant_utilization" : /tax|税率/i.test(rate![1]) ? "tax_rate" : "interest_rate";
    for (const e of project.plants) {
      const c = e.plant;
      if (hours && c.plant_utilization) {
        const factor = c.plant_utilization / value;
        for (const group of [c.plant_products, c.variable_opex_inputs])
          for (const s of Object.values(group))
            for (const k of ["production", "consumption"]) if (typeof s[k] === "number") s[k] *= factor;
      }
      c[key] = value;
    }
    if (!differences(latest(task).project, project).length)
      return { text: say("All plants already use this value.", "所有工厂已使用该值。") };
    return {
      text: say(
        "Review this assumption for all plants before accepting.",
        "请核对适用于所有工厂的假设，确认后生效。",
      ),
      version: {
        project,
        title: question,
        rule: hours ? rules[1] : "Record custom financial assumptions separately from reported values.",
      },
    };
  }
  if (task.demo && /route|case|famil|路线|案例|工厂|组合|黑粉/i.test(question))
    return {
      text: say(
        "Pages 14 and 20 specify 24 pretreatment + hydro, 8 direct pyro and 56 pretreatment + pyro combinations. Only these three families share the full battery-pack boundary. Black mass is an internal stream.",
        "第 14、20 页列出预处理接湿法 24 种、直接火法 8 种、预处理接火法 56 种。三族都从电池包开始，黑粉为内部物流。",
      ),
    };
  if (task.demo && /utilization|利用率|运行小时|capacity|处理量/i.test(question))
    return {
      text: say(
        "Page 19 uses 7,200 hours/year. At full load that gives 7,200 ÷ 8,760 = 82.19%. A reference 10 kt/year over 300 operating days gives 33,333.33 kg/day. See Parameters for the current values.",
        "第 19 页报告年运行 7,200 小时。按满负荷折算，利用率为 82.19%，参考进料为 33,333.33 kg/运行日。当前值见参数页。",
      ),
    };
  if (/missing|缺失|LCOP|成本/i.test(question))
    return {
      text: project.plants
        .map((e, i) => i + 1 + ". " + (missing(e).join(", ") || "Ready for backend validation"))
        .join("\n"),
    };
  return {
    text: say(
      "This demo can explain the BREX routes, list missing inputs or apply a scenario. Try “Set interest rate to 8%” or edit a single field in Parameters.",
      "演示支持解释 BREX 路线、列出缺失项和修改情景。可以试试“将利率改为 8%”，或在参数表编辑单个字段。",
    ),
  };
}

export function download(name: string, content: string) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(
    new Blob([content], {
      type: name.endsWith(".json") ? "application/json" : "text/plain;charset=utf-8",
    }),
  );
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10000);
}
