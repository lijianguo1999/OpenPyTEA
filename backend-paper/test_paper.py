"""Offline API + subprocess contract + real OpenPyTEA checks."""
import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

import httpx
import codex_cli
import paper_assistant
import responses_api
from main import app, compact_history, relevant_document_text, select_provenance
from openpytea.io import run_openpytea
from economics import CATEGORIES, apply_inputs, validate_conversions
from verify import decode

ROOT = Path(__file__).resolve().parents[1]
API = "/api/paper-projects"


class PaperTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        binary = self.root / "codex"
        self.enterContext(patch.dict(os.environ, CODEX_BIN=str(binary), OPENPYTEA_PAPER_JOBS=folder.name))
        binary.write_text('''#!/usr/bin/env python3
import sys,json,uuid
from pathlib import Path
args=sys.argv
assert args[1:3]==["exec","--json"] and "--cd" in args and args[-1]=="-"
assert not {"--disable","--ephemeral","--ignore-user-config","--sandbox","-c"}.intersection(args)
assert Path(args[args.index("--cd")+1])==Path.cwd()
state=Path("mock-session")
if state.exists():
    assert args[-3:-1]==["resume",state.read_text()]
else:
    assert "resume" not in args
    state.write_text(str(uuid.uuid4()))
print(json.dumps(dict(type="thread.started",thread_id=state.read_text())),flush=True)
print('{"type":"turn.started"}',flush=True)
print(json.dumps(dict(type="item.completed",item=dict(type="command_execution",command="private probe"))))
sys.stderr.write("X"*200000)
text=sys.stdin.read()
context=json.loads(text.splitlines()[-1])
documents=[Path(d["path"]).read_bytes() for d in context["documents"]]
assert documents[:2]==[b"sample",b"supplement"] and (len(documents)==2 or documents[2]==b"new source")
assert Path(context["runtime"]["repository"],"backend-paper","verify.py").is_file()
assert Path(context["runtime"]["python"]).exists()
if "economic_evidence" not in context:
    reply=Path(__file__).with_name("evidence.json").read_text()
else:
    reply=Path(__file__).with_name("answer.json").read_text()
    if "repair" not in context:
        fixture=json.loads(reply)
        fixture["project"]["plants"][0]["equipment"][0]["installation_factor"]=1
        reply=json.dumps(fixture)
    else:
        if "economics" in context["repair"]:
            assert context["repair"]["economics"]["issues"][0]["code"]=="unsupported_installation_factor"

Path(args[args.index("-o")+1]).write_text(reply)
print('{"type":"turn.completed"}')
''')
        binary.chmod(0o700)
        project = json.loads((ROOT / "examples/input_configs/case_brex/completed/project.json").read_text())
        data = dict(estimated=True, report="test", provenance=[{"path":"plants[0]", "type":"assumption"}],
                    project=project)
        (self.root / "answer.json").write_text(json.dumps(data))
        evidence = {"routes": [
            dict(name=route["name"], boundary="Test case", source_currency="USD", currency="USD",
                 cost_year=2024, conversion_basis="USD as reported", factor=1, references=[], inputs=[],
                 coverage={key: dict(status="not_applicable", basis="Fixture") for key in CATEGORIES})
            for route in project["plants"]
        ]}
        (self.root / "evidence.json").write_text(json.dumps(evidence))
        self.api_extract = Mock(return_value=(json.dumps(evidence), dict(
            provider="responses_api", model="test-model", response_id="resp-test", status="completed",
            usage=dict(input_tokens=10, output_tokens=5), input_files=["paper.md", "notes.txt"])))
        self.enterContext(patch.object(responses_api, "extract_evidence", self.api_extract))
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://local", headers={"X-OpenPyTEA": "paper"}))

    async def submit(self, mode="auto"):
        response = await self.client.post(API, data={"mode":mode}, files=[
            ("file", ("paper.md", b"sample")), ("supplements", ("notes.txt", b"supplement"))])
        self.assertEqual(response.status_code, 202, response.text)
        return API + "/" + response.json()["id"]

    async def test_reviewed_scenario_creates_an_independent_version(self):
        key = await self.submit()
        await self.client.get(key + "/events")
        task = (await self.client.get(key)).json()
        original = task["versions"][0]

        async def post(op, **body):
            return await self.client.post(key + "/actions", json=dict(op=op, rev=task["rev"], **body))

        row = dict(route=0, op="add", key="CO2_kg", value=0.255,
                   consumption=423600, mode="fixed")
        with patch("paper_assistant.request_text", return_value=(
                json.dumps({"changes": [row], "retain_credit": True}), {}, "test")):
            draft = await post("scenario_draft", ref=original["id"], text="第一条路线增加外购 CO₂，固定价格")
        self.assertEqual(draft.json(), {"changes": [row]})
        scenario = dict(base=original["id"], name="测试外购", basis="单独计费",
                        changes=[row, dict(route=0, op="finance", key="interest_rate", value=0.08)])
        duplicate = dict(scenario, changes=[row, row])
        self.assertEqual((await post("scenario_preview", scenario=duplicate)).status_code, 422)
        preview = await post("scenario_preview", scenario=scenario)
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertGreater(preview.json()["costs"][0]["delta"], 0)
        self.assertEqual((await self.client.get(key)).json(), task)
        self.assertEqual((await post("scenario", scenario=scenario)).status_code, 409)
        response = await post("scenario", scenario=scenario, review=preview.json())
        self.assertEqual(response.status_code, 200, response.text)
        saved = response.json()
        self.assertEqual(saved["versions"][0], original)
        self.assertEqual(saved["runs"], task["runs"])
        self.assertEqual(len(saved["versions"]), 2)
        current = saved["versions"][1]
        self.assertNotEqual(current["id"], original["id"])
        self.assertEqual(current["validation"]["scenario"]["modes"]["0"]["CO2_kg"], "fixed")
        self.assertTrue(current["validation"]["calculated"])
        self.assertNotEqual(current["validation"]["base_trials"][0]["lcop"],
                            original["validation"]["base_trials"][0]["lcop"])
        self.assertEqual((await post("scenario", scenario=scenario, review=preview.json())).status_code, 409)
        task = saved
        scenario.update(base=current["id"], changes=[dict(row, op="edit", value=0.2, mode="regional")])
        preview = await post("scenario_preview", scenario=scenario)
        updated = (await post("scenario", scenario=scenario, review=preview.json())).json()
        self.assertEqual(updated["versions"][-1]["validation"]["scenario"]["modes"]["0"]["CO2_kg"], "regional")
        task = updated
        scenario.update(base=task["versions"][-1]["id"], changes=[dict(route=0, op="remove", key="CO2_kg")])
        preview = await post("scenario_preview", scenario=scenario)
        deleted = (await post("scenario", scenario=scenario, review=preview.json())).json()
        self.assertNotIn("CO2_kg", deleted["versions"][-1]["project"]["plants"][0]["plant"]["variable_opex_inputs"])
        self.assertEqual(deleted["versions"][1], current)

    def test_purchase_draft_and_accounting_consent(self):
        from paper_scenario import Scenario, build_version, interpret, preview
        project = json.loads((self.root / "answer.json").read_text())["project"]
        project["plants"] = project["plants"][:1]
        plant = project["plants"][0]["plant"]
        plant["currency"] = "EUR"
        plant["variable_opex_inputs"] = {"reported_variable_opex_EUR_per_operating_day":
                                        {"consumption": 1, "price": 201150}}
        plant["plant_products"]["CO2_emissions_allowance_kg"] = {"production": 10, "price": 0.01}
        base = dict(id="original", project=project, validation=dict(calculated=True))
        task = {"versions": [base]}
        self.assertEqual(interpret("将折现率改为 8%", base, {})[0].value, 0.08)
        rows = interpret("将外购 CO₂ 价格修改为 0.255 EUR/kg，用量 17,650 kg/h", base, {})
        self.assertEqual(rows[0].consumption, 423600)
        self.assertEqual(rows[0].key, "CO2_kg")
        self.assertEqual(rows[0].mode, "regional")
        self.assertEqual(interpret("外购 CO₂ 固定价 0.255 EUR/kg", base, {})[0].mode, "fixed")
        with patch("paper_assistant.request_text", return_value=(json.dumps({"changes": [
            dict(route=0, op="add", key="electricity_kWh", value=0.06, consumption=240, mode="fixed")
        ]}), {}, "test")):
            self.assertEqual(interpret("新增购电", base, {})[0].mode, "regional")
        manual = Scenario(base="original", name="用电", basis="测试", changes=[
            dict(route=0, op="add", key="electricity_kWh", value=0.06, consumption=240),
            dict(route=0, op="edit", key="reported_variable_opex_EUR_per_operating_day", value=200000),
        ])
        self.assertEqual(preview(task, manual)[1]["modes"]["0"],
                         {"electricity_kWh": "regional", "reported_variable_opex_EUR_per_operating_day": "original"})
        manual.changes[-1].value = 201150
        _, unchanged = preview(task, manual)
        self.assertEqual(unchanged["modes"], {"0": {"electricity_kWh": "regional"}})
        self.assertEqual([r["key"] for r in unchanged["changes"]], ["electricity_kWh"])
        base["economic_evidence"] = {"routes": [dict(name=project["plants"][0]["name"],
            coverage={"electricity": {"status": "included_in_total"}})]}
        self.assertEqual(preview(task, manual)[1]["power_in_total"], [0])
        manual.changes[-1].value = 200000
        self.assertTrue(preview(task, manual)[1]["split"])
        draft = Scenario(base="original", name="采购", basis="假设", changes=rows)
        self.assertTrue(preview(task, draft)[1]["credits"])
        with self.assertRaisesRegex(ValueError, "汇总费用"):
            build_version(task, draft)
        draft.overlap = "split"
        with self.assertRaisesRegex(ValueError, "调减"):
            build_version(task, draft)
        draft.overlap = "additional"
        with self.assertRaisesRegex(ValueError, "政策抵扣"):
            build_version(task, draft)
        draft.changes = interpret("采购 CO₂ 价格 0.255 EUR/kg", base, {})
        self.assertIsNone(draft.changes[0].consumption)
        with self.assertRaisesRegex(ValueError, "日用量"):
            preview(task, draft)
        self.assertNotIn("CO2_kg", plant["variable_opex_inputs"])

    async def test_api_conversion_is_checked_against_source_units_and_production_basis(self):
        evidence = {"routes": [{
            "name": "D09 route", "currency": "EUR", "factor": 1,
            "inputs": [{
                "key": "co2_kg", "quantity": 834, "quantity_unit": "kg",
                "basis": "t_product", "price": 38.4, "price_unit": "t",
            }],
        }]}
        project = {"plants": [{"name": "D09 route", "plant": {
            "currency": "EUR",
            "plant_utilization": 0.9,
            "plant_products": {"formic_acid_kg": {"production": 36000}},
            "variable_opex_inputs": {},
        }}]}
        proposal = {"routes": [{"name": "D09 route", "inputs": [{
            "key": "co2_kg", "consumption": 30024, "price": 0.0384,
            "consumption_unit": "kg", "price_unit": "EUR/kg",
            "formula": "834 kg/t × 36 t/day; 38.4 EUR/t ÷ 1000",
            "basis": "Per operating day and per kg input",
        }]}]}
        checked = validate_conversions(evidence, project, proposal)
        self.assertEqual(checked["D09 route"]["co2_kg"]["consumption"], 30024)
        audit = apply_inputs(evidence, project, conversions=proposal)
        applied = project["plants"][0]["plant"]["variable_opex_inputs"]["co2_kg"]
        self.assertEqual(applied, {"consumption": 30024, "price": 0.0384})
        self.assertEqual(audit[0]["validation"], "passed_deterministic_check")
        bad = json.loads(json.dumps(proposal))
        bad["routes"][0]["inputs"][0]["consumption"] = 30025
        with self.assertRaisesRegex(ValueError, "deterministic validation"):
            validate_conversions(evidence, project, bad)

    async def test_rate_converted_locally_in_production(self):
        evidence = json.loads((self.root / "evidence.json").read_text())
        evidence["routes"][0]["inputs"].append(dict(
            key="grid_power_kWh", quantity=1, quantity_unit="MW", basis="rate",
            hours_per_operating_day=4, price=50, price_unit="MWh",
            quantity_source="Table 1", price_source="Table 2"))
        self.api_extract.return_value = (json.dumps(evidence), self.api_extract.return_value[1])
        with patch("responses_api.urllib.request.urlopen", side_effect=AssertionError) as remote:
            key = await self.submit()
            await self.client.get(key + "/events")
            task = (await self.client.get(key)).json()
            remote.assert_not_called()
        self.assertEqual(task["status"], "completed", task.get("error"))
        version = task["versions"][0]
        economics = version["validation"]["economics"]
        self.assertEqual(economics["conversion_api"]["provider"], "pint")
        row, = economics["conversion_audit"]
        self.assertEqual(row["converted_daily_cost"], 200)
        self.assertFalse(row["price_override"])
        inputs = version["project"]["plants"][0]["plant"]["variable_opex_inputs"]
        self.assertEqual(inputs["grid_power_kWh"], dict(consumption=4000, price=0.05))

    async def test_generate_repair_export(self):
        key = await self.submit()
        self.assertEqual((await self.client.get(key + "/project.json")).status_code, 409)
        events = await self.client.get(key + "/events")
        self.assertIn("data: ", events.text)
        task = (await self.client.get(key)).json()
        self.assertEqual(task["status"], "completed", task)
        self.assertTrue(task["runs"])
        self.assertEqual(task["runs"][-1]["id"], task["run_id"])
        run = (await self.client.get(key + "/runs/" + task["run_id"])).json()
        self.assertEqual(run["status"], "completed")
        self.assertTrue(run["events"])
        self.assertNotIn("private probe", events.text)
        self.assertIn("Validation", task["messages"][0]["text"])
        self.assertEqual(len(task["versions"][0]["validation"]["base_trials"]), 3)
        self.assertEqual(task["versions"][0]["validation"]["economics"]["status"], "calculated")
        self.assertEqual(task["versions"][0]["validation"]["economics"]["conversion_api"]["provider"], "not_required")
        self.assertEqual(self.api_extract.call_count, 1)
        self.assertEqual(task["evidence_call"]["provider"], "responses_api")
        folder = self.root / task["id"] / task["versions"][0]["id"]
        self.assertTrue((folder / "comparison.json").is_file())
        self.assertTrue((folder / "parameters.json").is_file())
        result = await self.client.get(key + "/project.json")
        self.assertEqual(result.json(), task["versions"][0]["project"])
        path = self.root / "download.json"
        path.write_bytes(result.content)
        runs = await asyncio.to_thread(run_openpytea, path, self.root / "results")
        self.assertEqual(len(runs["plants"]), 3)
        for plant in runs["plants"].values():
            self.assertIn("levelized_cost", plant)
        project = result.json()
        project["plants"][0]["plant"]["country"] = None
        invalid = await self.client.post(key + "/actions", json=dict(op="edit", rev=task["rev"], project=project))
        self.assertEqual(invalid.status_code, 422)
        self.assertEqual((await self.client.get(key + "/project.json")).json(), result.json())

    async def test_independent_sessions_and_follow_up(self):
        keys = await asyncio.gather(self.submit(), self.submit())
        await asyncio.gather(*(self.client.get(k + "/events") for k in keys))
        first, second = [(await self.client.get(k)).json() for k in keys]
        self.assertEqual(first["status"], "completed", first["progress"])
        self.assertEqual(second["status"], "completed", second["progress"])
        self.assertNotEqual(first["thread_id"], second["thread_id"])
        key = keys[0]
        rejected = await self.client.post(key + "/actions", json={
            "op": "message", "text": "Tell me about the paper", "rev": first["rev"],
        })
        self.assertEqual(rejected.status_code, 422)
        question_id = "question-test"
        jobs = app.state.jobs
        first = jobs.save(jobs.tasks[first["id"]], status="waiting", question={
            "id": question_id, "text": "Confirm this assumption", "options": [],
        })
        stale = await self.client.post(key + "/actions", json={
            "op": "answer_question", "text": "Keep all inputs", "ref": "expired", "rev": first["rev"],
        })
        self.assertEqual(stale.status_code, 409)
        response = await self.client.post(key + "/actions", json={
            "op": "answer_question", "text": "Keep all inputs", "ref": question_id, "rev": first["rev"],
        })
        self.assertEqual(response.status_code, 200, response.text)
        await self.client.get(key + "/events")
        updated = (await self.client.get(key)).json()
        self.assertEqual(updated["thread_id"], first["thread_id"])
        self.assertEqual(updated["status"], "completed", updated["progress"])
        self.assertTrue(updated["proposal"])
        self.assertEqual(self.api_extract.call_count, 2)

    async def test_read_only_assistant_does_not_start_a_production_run(self):
        key = await self.submit()
        await self.client.get(key + "/events")
        task = (await self.client.get(key)).json()
        run_id = task["run_id"]
        reply = dict(answer="The evidence record lists this parameter.", citations=["e0"])
        with patch("main.paper_assistant.answer", return_value=reply) as answer:
            response = await self.client.post(key + "/assistant/messages", json={
                "text": "Where is this value sourced?", "language": "en",
            })
            self.assertEqual(answer.call_args.args[-1], "en")
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["assistant"]["citations"][0]["id"], "e0")
        task_after = (await self.client.get(key)).json()
        self.assertEqual(task_after["run_id"], run_id)
        self.assertEqual(task_after["status"], "completed")
        messages = (await self.client.get(key + "/assistant/messages")).json()["messages"]
        self.assertEqual(len(messages), 2)

    async def test_evidence_reused_until_supplement_changes(self):
        key = await self.submit()
        await self.client.get(key + "/events")
        task = (await self.client.get(key)).json()
        self.assertEqual(task["status"], "completed", task["progress"])
        self.assertEqual(self.api_extract.call_count, 1)
        attachment = await self.client.post(key + "/files", files={"file": ("extra.md", b"new source")})
        self.assertEqual(attachment.status_code, 200, attachment.text)
        task = attachment.json()
        task = await self.client.post(key + "/actions", json=dict(op="reanalyze", rev=task["rev"]))
        self.assertEqual(task.status_code, 200, task.text)
        await self.client.get(key + "/events")
        updated = (await self.client.get(key)).json()
        self.assertEqual(updated["status"], "completed", updated["progress"])
        self.assertEqual(self.api_extract.call_count, 2)

    async def test_strict_does_not_publish_estimates(self):
        key = await self.submit("strict")
        await self.client.get(key + "/events")
        task = (await self.client.get(key)).json()
        self.assertEqual(task["status"], "failed")
        self.assertIn("Strict mode", task["progress"])
        self.assertEqual((await self.client.get(key + "/project.json")).status_code, 409)

    async def test_reject_invalid_file(self):
        result = await self.client.post(API, files={"file":("bad.pdf",b"bad")})
        self.assertEqual(result.status_code, 422)
        with self.assertRaises(ValueError):
            decode('{"a":1,"a":2}')

    def test_early_closing_brace(self):
        self.assertEqual(decode('{"report":"ok"},"provenance":[]}'), {"report":"ok","provenance":[]})
        with self.assertRaises(ValueError):
            decode('{"report":"ok"},"other":[]}')

    def test_redundant_trailing_object_braces(self):
        value = '{"project":{},"report":"ok","provenance":[],"estimated":false}}'
        self.assertEqual(decode(value), {"project":{},"report":"ok","provenance":[],"estimated":False})

    def test_assistant_context_keeps_relevant_page_markers(self):
        text = "--- paper.pdf, page 1 ---\nUnrelated route details.\n\n--- paper.pdf, page 8 ---\nInterest rate is eight percent."
        excerpt = relevant_document_text(text, "interest rate", limit=100)
        self.assertIn("page 8", excerpt)
        self.assertIn("Interest rate", excerpt)

    def test_assistant_accepts_json_and_plain_text_responses(self):
        self.assertEqual(paper_assistant.parse_answer(
            '{"answer":"Evidence answer","citations":["e0","unknown"]}', {"e0"}),
            ("Evidence answer", ["e0"]))
        self.assertEqual(paper_assistant.parse_answer(
            "Here is the answer. [e0]", {"e0"}), ("Here is the answer. [e0]", ["e0"]))
        self.assertEqual(paper_assistant.parse_answer(
            'Answer follows: {"answer":"Wrapped answer","citations":["r0"]}', {"r0"}),
            ("Wrapped answer", ["r0"]))
        self.assertEqual(paper_assistant.parse_answer(
            '{"answer":"Audited [e2、e7] and [r0].","citations":["r0"]}', {"e2", "e7", "r0"}),
            ("Audited [e2、e7] and [r0].", ["r0", "e2", "e7"]))

    def test_assistant_context_selection_keeps_assumptions_and_compacts_history(self):
        rows = [
            {"path": "plants[0].plant.tax_rate", "type": "assumption", "value": 0},
            {"path": "plants[0].plant.interest_rate", "type": "reported", "value": 0.08},
            {"path": "plants[1].plant.tax_rate", "type": "assumption", "value": 0},
        ]
        selected = select_provenance(rows, "请列出所有假设输入")
        self.assertEqual([row["type"] for _, row in selected], ["assumption", "assumption"])
        audited = select_provenance(rows + [
            {"path":"plants[2].plant.working_capital","type":"reported","value":0},
        ], "经济审计缺失项")
        self.assertIn("plants[2].plant.working_capital", [row["path"] for _, row in audited])
        history = [{"role":"assistant","text":"answer [e2、r0]","citations":[{"basis":"long"}],"call":{"usage":99}}]
        compact = compact_history(history)
        self.assertEqual(compact, [{"role":"assistant","text":"answer "}])

    def test_document_paths_for_scan_and_large_attachment(self):
        (self.root / "scan.pdf").write_bytes(b"%PDF-1.7")
        (self.root / "long.md").write_text("A" * 250000)
        docs = codex_cli.documents(self.root, [
            dict(id="scan.pdf", name="paper.pdf", pdf=True),
            dict(id="long.md", name="long.md", pdf=False),
        ])
        self.assertEqual(docs[0]["file"], "paper.pdf")
        self.assertEqual(Path(docs[1]["path"]).stat().st_size, 250000)
        self.assertNotIn("pages", docs[1])

    def test_api_extraction_prefers_local_markdown_mirror(self):
        pdf = self.root / "paper.pdf"
        mirror = self.root / "paper.md"
        pdf.write_bytes(b"%PDF-not-parsed")
        mirror.write_text("page marker and extracted paper text", encoding="utf-8")
        self.assertIn("page marker", responses_api.document_text(pdf, "paper.pdf"))

    async def test_cancel(self):
        key = await self.submit()
        task = (await self.client.get(key)).json()
        res = await self.client.post(key + "/actions", json=dict(op="cancel", rev=task["rev"], ref=task["job"]))
        self.assertEqual(res.json()["status"], "cancelled")
        self.assertEqual((await self.client.get(key + "/project.json")).status_code, 409)


class ProductUnitsTest(unittest.TestCase):
    def test_tonnes_and_kg_have_identical_inputs(self):
        from economics import expected_input, daily_product_kg
        for key, production in (("ethylene_t", 100), ("ethylene_kg", 100000)):
            plant = dict(plant_utilization=0.952, plant_products={key: dict(production=production)})
            self.assertEqual(daily_product_kg(plant), 100000)
            line = dict(quantity=19.0416666667, quantity_unit="MWh", price=49, price_unit="MWh", basis="t_product")
            qty, price = expected_input(line, plant, 1)
            self.assertAlmostEqual(qty, 1904166.66667)
            self.assertAlmostEqual(price, 0.049)
