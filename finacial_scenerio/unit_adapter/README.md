# 从论文原始量价到 OpenPyTEA 运行日输入

安装 `backend-paper/requirements.txt` 或 `finacial_scenerio/uq/requirements.txt` 中的 Pint 依赖。换算只在模型准备、地区复核和报价适配时执行。模型仍接收数字，蒙特卡洛抽样仍使用 NumPy。

## 输入与换算

论文证据保留原始数值和单位。以下示例中每个运行日以 100 MW 用电 4 小时，电价为每 MWh 50 个原币单位。

```json
{
  "key": "electricity_kWh",
  "quantity": 100,
  "quantity_unit": "MW",
  "basis": "rate",
  "hours_per_operating_day": 4,
  "price": 50,
  "price_unit": "MWh",
  "quantity_source": "示例运行条件",
  "price_source": "示例电价"
}
```

同币种时写入模型的消费量为 400,000 kWh/运行日，单价为 0.05/kWh，日费为 20,000。若全年每天都运行 4 小时，利用率取 1，年电量为 146,000 MWh。也可以按 24 小时等效运行日建模并取利用率 1/6。两种方式需要同步核对日产量，不能把同一停机时间扣减两遍。程序无法从功率单独推断利用率。

| 生产基准 basis | 数量单位示例 | 运行日量的计算 |
|---|---|---|
| operating_day | kg、kg/day | 直接换算分子单位 |
| year | t、t/year | 除以 365 × plant_utilization |
| kg_product | g/kg、kWh/kg | 乘主产品的日产千克数 |
| t_product | kg/t、MWh/t | 乘主产品的日产吨数 |
| rate | kW、MW、kg/s、t/h | 乘明确给出的每运行日小时数，按需换算秒和小时 |

- 复合单位的分母必须与 basis 一致。旧数据可以只填分子。rate 必须同时给出大于 0 且不超过 24 的 hours_per_operating_day。
- price_unit 只填计价分母。单价等于原价乘币种转换系数，再除以每个报价单位包含的模型单位数。程序按原报价单位独立复算日费，核对模型量乘单价。价格被用户修改时单独标记。
- 主产品支持 _kg、_t。投入支持 g、kg、t、short_ton、L、m3、Nm3、MJ、GJ、kWh、MWh、kWhth、MWhth 等，别名见 [registry.py](registry.py)。不解析任意文本单位表达式。ton 缺少吨制说明时拒绝换算。
- Nm3 仅适用于相同标况，不能直接当作现场 m3。热力标记与电力用途分开判断。明确的购电量仍必须取得地区电价或合规电力代理。没有物耗的费用总额不能直接套用商品单价。

## 物性代理和不确定性

预检和计算优先采用同维度报价。例如德国天然气报价按 kWh 时，换算为每 MWh 单价只需乘 1,000。若江苏报价按 kg 而模型按 kWh 计价，则需要额外热值。商品映射 API 可以提供带来源的工程代理。没有可靠代理时，普通商品保留论文价迁移。API 不负责生成地区价格。

`unit_conversion_proxy.factor` 表示一个报价单位对应的目标单位数。以 13.9 kWh/kg 为例，每千克价格除以 13.9 得每 kWh 价格。相对标准差为 r 时，采用对数标准差 `sqrt(log(1 + r²))`。这是对换算后价格施加的乘性误差，沿用报价的均值或中位数约定。它进入 E3 和 E4 的 transfer 组，同年、同商品、同来源、同单位对和倍率的物性代理跨路线与地区共享抽样。纯单位倍率不新增误差。该误差不抵扣地区价格预测误差。

## 审计与复核

- [论文量价应用](../../backend-paper/economics.py) 将换算记录写入版本的 `validation.economics.conversion_audit`。前端证据页区分本地 Pint 和历史 API 换算。
- [地区预检](../regional_tea/profile.py) 由同一份原始证据重新计算，在 `routes[].items[].evidence.unit_conversion` 中记录公式及日费。缺少结构化 inputs 的旧版本没有这项原文复核记录。
- [地区迁移](../scenario_uq/migration.py) 在 mapping.json 中记录报价倍率、物性代理及实际抽样因子。旧结果中的独立 conversion_proxy 组未进入当时的 E4 样本，历史回放保留原口径。要应用新规则需重新计算。

回归测试及实际样例见[回归记录](../../docs/regional_tea_uq_regression.zh-CN.md)。
