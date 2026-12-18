"""Generate year-specific assumptions from the same input series used by the run."""
from migration import config, factor_table
from proxy.planner import CNY, FX


def describe(data, base, extra):
    year = data["year"]
    rules = config("migration_rules")
    eur = next(
        p["audit"]["fx_factor"]
        for r in data["regions"]
        if r["id"].startswith("EU")
        for p in r["rows"][0]["params"]
        if p.get("audit", {}).get("source_unit") == "EUR/kWh"
    )
    intro = base.split("## 目标情景")[0]
    cashflow = base[base.index("各分项乘数") :]
    maps = extra[extra.index("中国边界取自") :]
    lines = [
        intro,
        f"""## {year} 年价格与投资

全部价格采用 {year} 年库内情景，地区代理和误差校准只使用该年。原始库中可能含指数推算价，尤其中国前期电价由 2024 年锚点回推。当地匹配只表示存在该地区情景，不能等同于实测。所有对比均限于单一年份。

人民币按 [世界银行年均汇率]({FX}) {CNY[year]:.8f} CNY/USD 折算，欧元采用情景库 {eur:.8f} USD/EUR。投资及资本关联固定费用按 CEPCI {factor_table(year)['cepci']*596.2:.1f}/596.2 换算。工资等非关联固定费用和去离子水按[美国 CPI]({rules['source']}) {rules['cpi'][year]:.6f}/{rules['cpi'][2020]:.6f} 迁移。建厂地区系数取 1。资本 T2/G4，非关联固定费用 T4/G5，水 T4/G4。保留论文未披露费用缺口。

## 匹配规则

A1 为目标工业电价。中国用两部制 110 kV，浙江优先大工业，不单独模拟需量费。欧洲两条路线年用电量分别为 183,940 和 318,240 MWh，均适用 IG 档，税费口径 X_VAT。A2 包含组合电压档、其他用量档或物料规格代理。液态或通用 CO₂ 代理纯 CO₂ 的规格及供应边界评分为 S3/B4 或 S4/B5。普通活性炭代理 Norit 取 S4/B4。B1 为省内局部、跨区或区域中位价。C 为论文迁移。各项成本占比按 E0 已建模成本计算，未量化项单列。

主排名要求当地目标电价及两项库内物料候选。探索性情景包含跨区电价、IC/ID 外推或活性炭缺价。其余替代归入代理估算。微型地区的工业选址可行性未经验证。

## 代理依据与同年校准

欧洲优先 IG，再依次尝试 IF、IE、ID、IC。以当年有成对记录地区的 IG 与对应档价格比的几何平均值修正。每次留出一个地区检验预测误差。表中误差为绝对百分比误差中位数。

|档位|地区数|修正乘数|直接替代误差|留一修正误差|对数 RMSE|
|---|---:|---:|---:|---:|---:|""",
    ]
    for k, f in data["proxy_pool"]["bands"].items():
        lines.append(
            f"|{k}|{f['n']}|{f['factor']:.5f}|{f['raw_mdape']:.1%}|{f['mdape']:.1%}|{f['rmse_log']:.4f}|"
        )
    lines.extend(["", "|候选池|地区数|中位价留一误差|中位价对数 RMSE|地区对对数 RMSE|", "|---|---:|---:|---:|---:|"])
    for k, f in data["proxy_pool"]["pools"].items():
        m = f["median"]
        if f["distinct_prices"] == 1:
            lines.append(f"|{k}|{m['n']}|同一价格|无法校准|无法校准|")
            continue
        lines.append(
            f"|{k}|{m['n']}|{m['mdape']:.1%}|{m['rmse_log']:.4f}|{f['donor']['rmse_log']:.4f}|"
        )
    lines.extend(
        [
            "",
            """欧洲 CO₂ 来自外部专用模型。相同报价无法验证地域差异，仍使用系谱先验。

缺少可用当地报价时，gpt-6-astra 仅建议同年候选来源或回退方法及 G/S 评分，需人工复核。模型没有提供价格。单地区代理采用候选池不同地区两两对数价差的均方根作为离散度参考，无法证明模型选择的地区对准确。中位价取同年候选池中位数，偶数时取中间两价平均并继承两者中较大对数标准差对应的原始记录。来源 ID 见参数映射。相同代理驱动的细小差异没有选址意义。

先继承来源 UQ，按轴补齐目标系谱方差，采用较保守的规格评分。对数总方差取该结果与经验对数均方误差的较大者，只追加差额。中位价及档位系数的留一法标准误在相应 G 或 S 迁移预算内分出共享分量，上限为该轴迁移标准差。相同年份、来源和因子 ID 的库价误差共享，地区剩余迁移误差分别抽样。两条路线共享同地区电价和 CO₂。每个样本在项目期内保持不变，不计算地区间配对胜率。

## 现金流与核对
""",
            cashflow,
            maps,
        ]
    )
    return "\n".join(lines)
