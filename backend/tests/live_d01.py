"""Live PDF + SI -> Codex paper task -> scenario runs. Uses the configured CLI account."""
import asyncio
import json
import tempfile
from pathlib import Path
from fastapi import UploadFile
from app.routers.extractions import Service, Store, create, act, Action
from app.routers.scenarios import Batch, run, complete, Completion
import math
import sys
from app.scenarios.engine import commodity

GUIDE = """阅读两份材料，按 S1-S3 重建两条路线，仅两条。分别核对正文10%利率、20年寿命、340生产日和各单价。标准化为 kg/运行日、kWh/运行日、水 m3/运行日。产品 CO。用年成本除原价和340日得消耗量。投入键 CO₂_feed, solid_carbon_feed(仅等离子), deionised_water(仅电解), conversion_electricity, separation_electricity。后续做税前 LCOP，未知主售价、税率留 null。设备按 S1 转换、分离系统的购置成本，分离项用购置小计减转换项。两台设备均填 param 0, process_type Fluids, cost_year=target_year=2020，安装系数 erection_factor=.25,instrumentation_factor=.06,piping_factor=.1,electrical_factor=.1,civil_factor=.2,structural_factor=lagging_factor=0,material_factor=1。plant 使用 currency USD、country United States、region Gulf Coast、process_type Fluids 仅作冻结设备成本基准，非实际厂址。working_capital 0；fixed_capital_components 用 osbl 0、dne 合并工程监督/施工/承包、contingency 表中预备费；operator_hourly_rate.rate 用年工资/10/1960。fixed_opex_components 按 S2，使用 laboratory_charges、maintenance_costs(含电堆翻修)、taxes_insurance_costs、general_plant_overhead；supervision_costs,direct_salary_overhead,rent_of_land_costs,environmental_charges,operating_supplies,interest_working_capital,patents_royalties,distribution_selling_costs,RnD_costs 全设零避免重复计。两台设备必须 category="Reported system"；四种 ramp 字段 capex_ramp,production_ramp,fixed_opex_ramp,variable_opex_ramp 都取 [1] 保持即时投产，fixed_opex_factors 设 patents_royalties,distribution_selling,rnd,working_capital_interest 四项为0。复核812000/10/1960=41.42857142857143，等离子碳消耗3311688/0.45/340=21645.019607843137。分离两项购置成本分别11773647和13900984。记录口径与假设。输出尽量精简，按指定协议。"""

D01 = Path("examples/paper_cases/d01_co_plasma_electrolysis/scenario_test")
CORRECTION = """请用 project 动作返回完整修正项目，保留名称和键。按 SI 逐项核对，明确授权下列口径，无需再问。fixed_opex_components 必须包含全部13项，前四项 laboratory_charges,maintenance_costs,taxes_insurance_costs,general_plant_overhead 按 S2 合并，另九项 supervision_costs,direct_salary_overhead,rent_of_land_costs,environmental_charges,operating_supplies,interest_working_capital,patents_royalties,distribution_selling_costs,RnD_costs 必须显式填0，否则引擎自动加费。按S2固定费用总额应为4724797和8349387。原价电0.03水14活性炭0.45 CO₂ 0.04。复核日电耗和水量，等离子转换469338.3333333334，分离72388.5294117647，CO₂ 83525.88235294117；电解转换853068.5294117647，分离83413.72549019608，水46.68403361344538，CO₂ 163492.0588235294。按已确认的建模要求。报告和provenance简明。"""


async def test(mode, existing=None):
    if existing:
        s = Service(Store(Path(existing)))
        result = s.store.list("paper")[0]
        assert result["status"] == "ready"
        return await verify(s, result)

    from contextlib import ExitStack

    root = Path(tempfile.mkdtemp(prefix="d01-" + mode))
    print(mode, root, flush=True)
    s = Service(Store(root))
    with ExitStack() as stack:
        files = [
            UploadFile(stack.enter_context(f.open("rb")), filename=f.name)
            for f in sorted(Path("论文/CO").glob("D01*.pdf"))
        ]
        instruction = GUIDE if mode == "auto" else "先返回 question 动作确认是否使用 SI S1-S3 基准，不要先生成项目。"
        t = await create(files[0], instruction, "default", mode, s, files[1:])

    async def wait():
        await s.jobs[t["id"]]
        r = s.store.get(t["id"])
        print(mode, r["status"], r["progress"], flush=True)
        return r

    result = await wait()
    if mode == "cooperative":
        assert result["status"] == "waiting"
        await act(
            t["id"],
            Action(
                op="message",
                text="确认。" + GUIDE + "无需再问。",
                ref=result["question"]["id"],
                rev=result["rev"],
            ),
            s,
        )
        after = await wait()
        assert after["thread"] == result["thread"]
        result = after
    assert result["status"] == "ready"
    return await verify(s, result)


async def verify(s, result):
    mode = result["mode"]
    t = result
    v = result["versions"][-1]
    assert len(v["project"]["plants"]) == 2
    settings = json.loads(
        Path(
            "examples/paper_cases/d01_co_plasma_electrolysis/scenario_test/settings.json"
        ).read_text()
    )
    for i, e in enumerate(v["project"]["plants"]):
        settings["route_details"][str(i)]["units"] = {
            k: "kWh" if commodity(k) == "electricity" else ("m3" if "water" in k else "kg")
            for k in e["plant"]["variable_opex_inputs"]
        }
    await complete(
        Completion(
            batch=Batch(paper_id=t["id"], version_id=v["id"], **settings),
            rev=t["rev"],
            autonomous=mode == "auto",
            instructions=GUIDE + CORRECTION,
        ),
        s,
    )
    await s.jobs[t["id"]]
    current = s.store.get(t["id"])
    print(mode, current["status"], current["progress"], flush=True)
    assert current["thread"] == result["thread"]
    if mode == "cooperative":
        assert current["status"] == "review"
        assert all(
            r["status"] == "completed" for r in current["proposal"]["validation"]["scenario_trials"]
        )
        current = await act(
            t["id"], Action(op="accept", ref=current["proposal"]["id"], rev=current["rev"]), s
        )
    assert current["status"] == "ready"
    v = current["versions"][-1]
    assert len(v["validation"]["scenario_trials"]) == 6
    job = await run(Batch(paper_id=t["id"], version_id=v["id"], **settings), s)
    await s.jobs[job["id"]]
    out = s.store.get(job["id"], "scenario")
    print(
        mode,
        [(r.get("result", {}).get("lcop"), r["gaps"], r.get("error")) for r in out["rows"]],
        flush=True,
    )
    assert out["status"] == "completed" and len(out["rows"]) == 6
    reference = json.loads((D01 / "results/resolution.json").read_text())["runs"]
    for r, expected in zip(out["rows"], reference):
        assert math.isclose(r["result"]["lcop"], expected["result"]["lcop"], abs_tol=1e-7)
    await s.shutdown()


async def main():
    if len(sys.argv) > 1:
        return await test("auto") if sys.argv[1] == "auto" else await test(None, sys.argv[1])
    answers = await asyncio.gather(test("auto"), test("cooperative"), return_exceptions=True)
    for value in answers:
        if isinstance(value, Exception):
            raise value


if __name__ == "__main__":
    asyncio.run(main())
