import type { RegionalPreflight } from "./api";
import type { Version } from "./model";
import { initial, physicalUnit, type ScenarioChange } from "./scenario";

const labels = { full: "地区报价有差异", limited: "地区差异有限", none: "无地区报价差异" };
const categories = {
  electricity: "电力",
  feedstock: "原料",
  water: "水",
  steam: "蒸汽",
  fuel: "燃料",
  catalyst: "催化剂",
  solvent: "溶剂",
  other_consumables: "其他耗材",
  waste: "废物处理",
};

// Show the conversion as a reference only. Gross process demand may not be net purchases.
function dailyRates(basis: string) {
  const values = new Set<string>();
  for (const match of basis.matchAll(
    /(?<![\d.,/−-])([\d]+(?:,\d{3})*(?:\.\d+)?)\s*(kW|MW|kg\/h|t\/h)(?![a-zA-Z/])/g,
  )) {
    const n = Number(match[1].replaceAll(",", ""));
    const unit = match[2].replace(/\/h$/, "").replace(/W$/, "Wh");
    if (Number.isFinite(n) && n > 0)
      values.add(
        match[0] +
          " × 24 h = " +
          (n * 24).toLocaleString("zh-CN", { maximumSignificantDigits: 9 }) +
          " " +
          unit +
          "/运行日",
      );
  }
  return [...values].slice(0, 3);
}

export default function RegionalDiagnostics({
  check,
  version,
  approved,
  approve,
  disabled,
  edit,
}: {
  check: RegionalPreflight;
  version: Version;
  approved: boolean;
  approve: (value: boolean) => void;
  disabled: boolean;
  edit: (row: ScenarioChange) => void;
}) {
  const stats = check.variation ?? [];
  const uniform = stats.some((v) => v.level === "none");
  const items = check.economic_mapping?.items ?? [];
  const suggestions = version.project.plants.flatMap(({ name, plant }, route) => {
    const coverage = version.economic_evidence?.routes.find((v) => v.name === name)?.coverage;
    const keys = Object.keys(plant.variable_opex_inputs);
    const hasPower =
      keys.some((k) => /electricity|购电|用电|电耗|电力|electrolysis/i.test(k)) ||
      items.some((m) => m.route_name === name && m.commodity === "electricity");
    return Object.entries(categories).flatMap(([category, label]) => {
      const evidence = coverage?.[category];
      if (!evidence || !["missing", "included_in_total"].includes(evidence.status)) return [];
      if (category === "electricity" && hasPower) return [];
      return [{ route, name, category, label, ...evidence }];
    });
  });
  const fixed = items.filter((m) => m.status === "fixed" && physicalUnit(m.key));
  return (
    <>
      {check.ready &&
        stats.map((v) => (
          <div key={v.year} className={"ps-variation ps-" + v.level} role="status">
            <strong>
              {v.year} · {labels[v.level]}
            </strong>
            <span>
              {v.regions} 个地区 · {v.groups} 组有效价格组合
            </span>
            {v.level === "none" && <span>预计各地区成本相同，无法据此比较选址。</span>}
            {v.level === "limited" && <span>存在共享报价、缺价或未匹配项，请核对后手动启动。</span>}
            {v.routes.length > 1 && (
              <small>{v.routes.map((r) => r.route + " " + r.groups + " 组").join(" · ")}</small>
            )}
          </div>
        ))}
      {check.ready && uniform && (
        <label className="ps-consent">
          <input
            type="checkbox"
            checked={approved}
            disabled={disabled}
            onChange={(e) => approve(e.target.checked)}
          />
          已了解部分或全部年份没有地区报价差异，仍要计算
        </label>
      )}
      {fixed.map((m) => {
        const route = version.project.plants.findIndex((p) => p.name === m.route_name);
        if (route < 0) return null;
        return (
          <div key={m.route + m.key} className="ps-pricing">
            <span>
              {m.route} · {m.key} 使用固定价格，所有地区仅换汇
            </span>
            <button
              className="paper-link"
              disabled={disabled}
              onClick={() => edit({ ...initial(version, route, "edit", m.key), mode: "regional" })}
            >
              预览改用地区价 →
            </button>
          </div>
        );
      })}
      {!!suggestions.length && (
        <details className="ps-evidence">
          <summary>
            查看论文补充建议 · {suggestions.length} 项
            {suggestions.some((s) => s.category === "electricity") && " · 电力未单列"}
          </summary>
          {suggestions.map((s) => (
            <section key={s.route + s.category}>
              <div className="ps-pricing">
                <strong>
                  {s.name} · {s.label} ·{" "}
                  {s.status === "included_in_total" ? "已计入汇总费用" : "原文证据待补充"}
                </strong>
                <button
                  disabled={disabled}
                  className="paper-link"
                  onClick={() =>
                    edit(
                      initial(version, s.route, "add", s.category === "electricity" ? "electricity_kWh" : ""),
                    )
                  }
                >
                  {s.category === "electricity" ? "补充购电量" : "补充投入"} →
                </button>
              </div>
              <p>{s.basis}</p>
              {dailyRates(s.basis).map((rate) => (
                <small key={rate}>按全天连续运行折算 · {rate}</small>
              ))}
              <small>
                {s.status === "included_in_total" && "拆分时请同时调减原汇总费用。"}
                {s.category === "electricity"
                  ? "请核实净购电量和每千瓦时电价，设备功率不能直接当作净购电量。"
                  : "请核实采购边界、物耗及单价。已有投入可直接在情景修改中编辑。"}
              </small>
            </section>
          ))}
        </details>
      )}
    </>
  );
}
