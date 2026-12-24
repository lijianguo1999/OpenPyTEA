import { useState } from "react";
import { action } from "./api";
import type { Task, Version } from "./model";

import {
  chargeField,
  needsPricingChoice,
  physicalUnit,
  finance,
  ops,
  initial,
  type Amount,
  type ScenarioChange,
  type ScenarioReview,
} from "./scenario";

const fmt = (v: number) => v.toLocaleString("zh-CN", { maximumSignificantDigits: 10 });

function amount(value: Amount, unit: string, charge: ReturnType<typeof chargeField>) {
  if (value === null) return "未列入";
  if (typeof value === "number") return unit === "比例" ? fmt(value * 100) + "%" : fmt(value) + " " + unit;
  if (charge)
    return (
      fmt(charge.field === "value" ? value.price : value.consumption) +
      " " +
      unit.split("/")[0] +
      "/" +
      charge.period
    );
  return fmt(value.consumption) + " " + unit.split("/")[1] + "/日 × " + fmt(value.price) + " " + unit;
}

export function ScenarioSummary({ review, version }: { review: ScenarioReview; version: Version }) {
  const plants = version.project.plants;
  return (
    <div className="paper-stack">
      {review.changes.map((row, i) => {
        const charge = chargeField(version, row);
        return (
          <div key={i} className="ps-summary">
            <small>
              {plants[row.route].name} · {ops[row.op]}{" "}
              {row.op === "finance" || row.op === "remove"
                ? ""
                : row.mode === "original"
                  ? "· 沿用原匹配方式"
                  : row.mode === "fixed"
                    ? charge
                      ? "· 固定金额"
                      : "· 固定价格"
                    : "· 地区价格"}
            </small>
            <strong>{row.op === "finance" ? finance[row.key as keyof typeof finance] : row.key}</strong>
            <div>
              {amount(row.before, row.unit, charge)} → <b>{amount(row.after, row.unit, charge)}</b>
            </div>
          </div>
        );
      })}
      {review.costs.map((c) => (
        <div className="ps-cost" key={c.route}>
          <small>
            {plants[c.route].name} · 年变动费用（{c.currency}）
          </small>
          <strong>
            {fmt(c.before)} → {fmt(c.after)}
          </strong>
          <span>
            变化 {c.delta > 0 ? "+" : ""}
            {fmt(c.delta)} {c.currency}/年
          </span>
        </div>
      ))}
    </div>
  );
}

export default function ScenarioEditor({
  task,
  base,
  selectBase,
  cancel,
  saved,
  query,
  initialRows,
}: {
  task: Task;
  base: Version;
  selectBase: (id: string) => void;
  cancel: () => void;
  saved: (task: Task) => void;
  query: string;
  initialRows?: ScenarioChange[];
}) {
  const plants = base.project.plants;
  const [name, setName] = useState("方案 " + task.versions.length);
  const [basis, explain] = useState(query);
  const [rows, change] = useState<ScenarioChange[]>(initialRows ?? [initial(base, 0)]);
  const [review, preview] = useState<ScenarioReview>();
  const [overlap, acknowledge] = useState(false);
  const [credit, retain] = useState(false);
  const [busy, wait] = useState(false);
  const [error, warn] = useState("");
  const locked = busy;
  const pricingConflict = rows.some((row) => needsPricingChoice(base, row));
  const incomplete = rows.some(
    (r) =>
      !r.key ||
      (r.op === "add" && !physicalUnit(r.key)) ||
      (r.op !== "remove" && (r.value === null || (r.op !== "finance" && r.consumption === null))),
  );
  async function submit() {
    const scenario = {
      base: base.id,
      name: name.trim(),
      basis: basis.trim(),
      changes: rows,
      overlap: overlap && review ? (review.split ? "split" : "additional") : null,
      retain_credit: !!review && credit,
    };
    warn("");
    wait(true);
    try {
      if (review) {
        saved(await action(task, "scenario", { scenario, review }));
      } else {
        const result = await action<ScenarioReview>(task, "scenario_preview", { scenario });
        acknowledge(false);
        retain(false);
        preview(result);
      }
    } catch (e) {
      warn(String(e));
    } finally {
      wait(false);
    }
  }
  return (
    <section className="card paper-results ps-editor" aria-busy={busy}>
      <div className="paper-row paper-head">
        <h2>{review ? "确认情景修改" : "情景修改"}</h2>
        <button className="paper-link" disabled={locked} onClick={cancel}>
          取消修改
        </button>
      </div>
      <div className="paper-scroll" key={review ? "review" : "edit"}>
        {review ? (
          <div className="paper-stack">
            <strong>
              v{task.versions.indexOf(base) + 1} → {name}
            </strong>
            <small>修改依据 · {basis}</small>
            <small>仅修改下列项目，其他投入沿用基准版本的匹配方式。</small>
            <ScenarioSummary review={review} version={base} />
            {!!review.aggregates.length && (
              <div className="ps-risk">
                <strong>核查重复计费</strong>
                {review.power_in_total?.length ? (
                  <p>
                    {review.power_in_total.map((i) => plants[i].name).join("、")}{" "}
                    的论文证据显示电费已计入汇总费用。拆分原有用电时，请返回并调减对应费用。
                  </p>
                ) : (
                  <p>{review.aggregates.join("、")} 可能已含新增投入。若已计入，请返回并同时调减原费用。</p>
                )}
                <label>
                  <input
                    type="checkbox"
                    checked={overlap}
                    disabled={locked}
                    onChange={(e) => acknowledge(e.target.checked)}
                  />
                  {review.split
                    ? "已核对拆分依据，并调减原汇总费用"
                    : review.power_in_total?.length
                      ? "确认本次为原汇总费用之外的额外用电，并已核实无重复计费"
                      : "按原汇总费用不含新增投入的假设，额外计入"}
                </label>
              </div>
            )}
            {!!review.credits.length && (
              <div className="ps-risk">
                <strong>政策收入与采购支出单独核算</strong>
                {review.credits.map((c) => (
                  <p key={c.route + c.key}>
                    {plants[c.route].name} · {c.key} · {fmt(c.price)}{" "}
                    {plants[c.route].plant.currency ?? "USD"}/{c.key.split("_").at(-1)}
                  </p>
                ))}
                <label>
                  <input
                    type="checkbox"
                    checked={credit}
                    disabled={locked}
                    onChange={(e) => retain(e.target.checked)}
                  />
                  确认保留以上收入，地区计算时沿用原收入并按价格指数调整
                </label>
              </div>
            )}
            <p>确认后运行 Tea Audit Agent 基准校验，成功后保存为独立版本。地区计算需另行手动启动。</p>
          </div>
        ) : (
          <fieldset className="paper-stack" disabled={locked}>
            <label>
              基准版本
              <select
                value={base.id}
                onChange={(e) => {
                  if (window.confirm("切换基准版本将清空当前修改，确定继续吗？")) selectBase(e.target.value);
                }}
              >
                {task.versions.map((v, i) => (
                  <option key={v.id} value={v.id} disabled={!v.validation?.calculated}>
                    v{i + 1} · {v.title}
                  </option>
                ))}
              </select>
            </label>
            <label>
              情景名称
              <input maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
            </label>
            {rows.map((row, i) => {
              const p = plants[row.route].plant;
              const replace = (patch: Partial<ScenarioChange>) => {
                warn("");
                change(rows.map((v, j) => (i === j ? { ...v, ...patch } : v)));
              };
              const unit = physicalUnit(row.key);
              const power = row.op === "add" && /electricity|购电|电力/i.test(row.key);
              const totals = power
                ? Object.keys(p.variable_opex_inputs)
                    .filter((key) => !rows.some((r) => r.route === row.route && r.key === key))
                    .map((key) => initial(base, row.route, "edit", key))
                    .filter((r) => chargeField(base, r))
                : [];
              const charge = chargeField(base, row);
              const original = p.variable_opex_inputs[row.key];
              const unchanged =
                original &&
                row.value === original.price &&
                row.consumption === original.consumption &&
                row.mode === initial(base, row.route, "edit", row.key).mode;
              const canAddCO2 =
                /co[2₂]|二氧化碳/i.test(
                  [plants[row.route].name, ...Object.keys(p.plant_products)].join(" "),
                ) &&
                ![
                  ...Object.keys(p.variable_opex_inputs),
                  ...rows.filter((v) => v.route === row.route).map((v) => v.key),
                ].some((k) => /^(co2|captured_co2|carbon_dioxide)_kg$/i.test(k));
              const addPhysical = () => {
                const next = initial(base, row.route, "add", canAddCO2 ? "CO2_kg" : "");
                if (unchanged) replace(next);
                else change([...rows, next]);
              };
              const choices =
                row.op === "finance"
                  ? finance
                  : Object.fromEntries(Object.keys(p.variable_opex_inputs).map((k) => [k, k]));
              return (
                <div className="ps-change" key={i}>
                  <div className="paper-row">
                    <strong>修改 {i + 1}</strong>
                    {rows.length > 1 && (
                      <button className="paper-link" onClick={() => change(rows.filter((_, j) => j !== i))}>
                        移除此条
                      </button>
                    )}
                  </div>
                  <label>
                    技术路线
                    <select
                      value={row.route}
                      onChange={(e) => replace(initial(base, +e.target.value, row.op))}
                    >
                      {plants.map((v, j) => (
                        <option key={j} value={j}>
                          {v.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <div className="ps-pair">
                    <label>
                      操作
                      <select
                        value={row.op}
                        onChange={(e) =>
                          replace(initial(base, row.route, e.target.value as ScenarioChange["op"]))
                        }
                      >
                        {Object.entries(ops).map(([k, v]) => (
                          <option key={k} value={k}>
                            {v}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      参数
                      {row.op === "add" ? (
                        <input
                          placeholder="如 CO2_kg"
                          value={row.key}
                          onChange={(e) => replace({ key: e.target.value.trim() })}
                        />
                      ) : (
                        <select
                          value={row.key}
                          onChange={(e) => replace(initial(base, row.route, row.op, e.target.value))}
                        >
                          {Object.entries(choices).map(([k, v]) => (
                            <option key={k} value={k}>
                              {v}
                            </option>
                          ))}
                        </select>
                      )}
                    </label>
                  </div>
                  {row.op === "finance" ? (
                    <label>
                      {row.key === "project_lifetime" ? "寿命（年）" : "比例（0–1，如 8% 填 0.08）"}
                      <input
                        type="number"
                        step="any"
                        value={row.value ?? ""}
                        onChange={(e) => replace({ value: e.target.value === "" ? null : +e.target.value })}
                      />
                    </label>
                  ) : (
                    row.op !== "remove" && (
                      <>
                        {charge ? (
                          <label>
                            汇总费用（{p.currency ?? "USD"}/{charge.period}）
                            <input
                              type="number"
                              step="any"
                              value={row[charge.field] ?? ""}
                              onChange={(e) =>
                                replace({ [charge.field]: e.target.value === "" ? null : +e.target.value })
                              }
                            />
                          </label>
                        ) : (
                          <div className="ps-pair">
                            <label>
                              日用量（{unit ?? "计费单位"}/运行日）
                              <input
                                type="number"
                                step="any"
                                placeholder="请填写日用量"
                                value={row.consumption ?? ""}
                                onChange={(e) =>
                                  replace({ consumption: e.target.value === "" ? null : +e.target.value })
                                }
                              />
                            </label>
                            <label>
                              单价（{p.currency ?? "USD"}/{unit ?? "计费单位"}）
                              <input
                                type="number"
                                step="any"
                                value={row.value ?? ""}
                                onChange={(e) =>
                                  replace({ value: e.target.value === "" ? null : +e.target.value })
                                }
                              />
                            </label>
                          </div>
                        )}
                        {power && (
                          <small>
                            按净购电量填写。年购电量会影响同路线电价档位。已计入汇总费用时，请同时调减相应费用。
                          </small>
                        )}
                        {totals.map((total) => (
                          <button
                            key={total.key}
                            className="paper-link"
                            onClick={() => change([...rows, total])}
                          >
                            ＋ 同时编辑汇总费用 · {total.key}
                          </button>
                        ))}
                        {unit ? (
                          <label>
                            地区计算定价
                            <select
                              value={row.mode}
                              onChange={(e) => replace({ mode: e.target.value as ScenarioChange["mode"] })}
                            >
                              {row.op === "edit" && <option value="original">沿用论文原有匹配规则</option>}
                              <option value="regional">地区价格 · 优先使用兼容的当地报价</option>
                              <option value="fixed">固定价格 · 所有地区仅按目标年换汇</option>
                            </select>
                          </label>
                        ) : row.op === "add" ? (
                          <small>
                            请在名称末尾加上实物单位，如 CO2_kg 或 electricity_kWh，再选择定价方式。
                          </small>
                        ) : (
                          <div className="ps-charge">
                            {needsPricingChoice(base, row) ? (
                              <>
                                <strong role="alert">请核对定价方式</strong>
                                <span>
                                  此项无法使用地区报价。请核对金额，或将操作切换为「新增投入」填写实物用量与单价。
                                </span>
                                <button
                                  className="paper-link"
                                  onClick={() =>
                                    replace({
                                      mode: "fixed",
                                      ...(charge?.field === "value"
                                        ? { consumption: charge.multiplier }
                                        : charge
                                          ? { value: charge.multiplier }
                                          : {}),
                                    })
                                  }
                                >
                                  按固定金额处理
                                </button>
                              </>
                            ) : (
                              <>
                                <span>
                                  {row.mode === "fixed"
                                    ? "此项使用固定金额换汇。"
                                    : "此项沿用原费用迁移方式。"}
                                  地区报价需单独填写实物用量和单价。
                                </span>
                                <label>
                                  费用处理
                                  <select
                                    value={row.mode}
                                    onChange={(e) =>
                                      replace({ mode: e.target.value as ScenarioChange["mode"] })
                                    }
                                  >
                                    <option value="original">沿用论文原费用迁移方式</option>
                                    <option value="fixed">固定金额 · 仅按目标年换汇</option>
                                  </select>
                                </label>
                                <button className="paper-link" onClick={addPhysical}>
                                  {unchanged ? "改为新增" : "另加"}
                                  {canAddCO2 ? " CO₂ 采购" : "实物投入"} →
                                </button>
                              </>
                            )}
                          </div>
                        )}
                      </>
                    )
                  )}
                </div>
              );
            })}
            <button
              className="paper-link"
              onClick={() => change([...rows, initial(base, rows.at(-1)?.route ?? 0, "add")])}
            >
              ＋ 添加一条修改
            </button>
            <label>
              修改依据或情景假设
              <textarea
                rows={3}
                maxLength={2000}
                placeholder="请注明数据来源及费用是否已计入原模型"
                value={basis}
                onChange={(e) => explain(e.target.value)}
              />
            </label>
          </fieldset>
        )}
      </div>
      <div className="paper-actions ps-footer">
        {error && <span role="alert">{error}</span>}
        {!error && !review && (incomplete || !basis.trim()) && (
          <small>{incomplete ? "请补齐参数、用量和数值" : "请填写修改依据"}</small>
        )}
        {review && (
          <button className="btn-secondary" disabled={locked} onClick={() => preview(undefined)}>
            返回修改
          </button>
        )}
        <button
          className="btn-primary"
          disabled={
            locked ||
            pricingConflict ||
            incomplete ||
            !name.trim() ||
            !basis.trim() ||
            !!(review && ((review.aggregates.length && !overlap) || (review.credits.length && !credit)))
          }
          onClick={submit}
        >
          {busy ? (review ? "正在校验…" : "正在预览…") : review ? "确认并校验" : "预览修改"}
        </button>
      </div>
    </section>
  );
}
