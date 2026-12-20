import type { Version } from "./model";

export const finance = {
  interest_rate: "折现率",
  tax_rate: "税率",
  plant_utilization: "产能利用率",
  project_lifetime: "项目寿命",
};
export const ops = { edit: "修改投入", add: "新增投入", remove: "删除投入", finance: "经济参数" };
export type ScenarioChange = {
  route: number;
  op: keyof typeof ops;
  key: string;
  value: number | null;
  consumption: number | null;
  mode: "fixed" | "regional" | "original";
};

// Match the model units accepted by the paper scenario preview.
export function physicalUnit(key: string) {
  return key.match(/(?:^|_)(kg|t|g|short_ton|kWh|MWh|MJ|GJ|kWhth|MWhth|L|m3|Nm3)$/)?.[1];
}

// Money can be stored on either side of the model's quantity × price pair.
// Preserve the original accounting multiplier when editing the amount.
export function chargeField(version: Version, row: ScenarioChange) {
  if (row.op !== "edit" && row.op !== "remove") return;
  const plant = version.project.plants[row.route].plant;
  const old = plant.variable_opex_inputs[row.key];
  if (!old) return;
  const key = row.key.toLowerCase();
  const currency = (plant.currency ?? "USD").toLowerCase();
  if (key.endsWith("_operating_day") && old.consumption === 1)
    return { field: "value", period: "运行日", multiplier: old.consumption } as const;
  if (old.price === 1 && (key.endsWith("_" + currency) || key.endsWith("_" + currency + "_per_day")))
    return { field: "consumption", period: "运行日", multiplier: old.price } as const;
  if (key.endsWith("_cost_year") && typeof old.consumption === "number")
    return { field: "value", period: "年", multiplier: old.consumption } as const;
}

export function needsPricingChoice(version: Version, row: ScenarioChange) {
  if (row.op !== "edit") return false;
  const charge = chargeField(version, row);
  return (
    (!physicalUnit(row.key) && row.mode === "regional") ||
    (charge && charge.multiplier !== (charge.field === "value" ? row.consumption : row.value))
  );
}

export type Amount = number | { price: number; consumption: number } | null;
export type ScenarioReview = {
  changes: (ScenarioChange & { before: Amount; after: Amount; unit: string })[];
  costs: { route: number; before: number; after: number; delta: number; currency: string }[];
  aggregates: string[];
  power_in_total?: number[];
  credits: { route: number; key: string; price: number; production: number }[];
  split: boolean;
  modes: Record<string, Record<string, ScenarioChange["mode"]>>;
};
export function initial(
  version: Version,
  route: number,
  op: ScenarioChange["op"] = "edit",
  selected?: string,
): ScenarioChange {
  const plant = version.project.plants[route].plant;
  const inputs = plant.variable_opex_inputs;
  const key = selected ?? (op === "finance" ? "interest_rate" : op === "add" ? "" : Object.keys(inputs)[0]);
  const value = op === "finance" ? plant[key as keyof typeof finance] : inputs[key]?.price;
  const quantity = inputs[key]?.consumption;
  return {
    route,
    op,
    key,
    value: typeof value === "number" ? value : null,
    consumption: typeof quantity === "number" ? quantity : null,
    mode:
      op === "add"
        ? "regional"
        : op === "edit"
          ? (version.validation?.scenario?.modes[route]?.[key] ?? "original")
          : "fixed",
  };
}

export function scenarioField(version: Version, route: number, path: string) {
  if (Object.hasOwn(finance, path)) return initial(version, route, "finance", path);
  if (path.startsWith("[")) {
    const [group, key] = JSON.parse(path);
    if (group === "variable_opex_inputs") return initial(version, route, "edit", key);
  }
}
