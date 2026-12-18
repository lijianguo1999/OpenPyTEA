"""Offline business workflow and calculation checks. No CLI or network required."""
import asyncio
import json
import tempfile
import unittest
from copy import deepcopy
from unittest.mock import patch
from pathlib import Path
from fastapi import HTTPException, UploadFile
from app.routers import extractions as api
from app.extraction import protocol as proto


def draft(rows=None):
    return dict(
        action="project",
        message="Three routes",
        report="Cost basis",
        provenance=rows or [],
        project=deepcopy(proto.TEMPLATE),
    )


class Workbench(unittest.IsolatedAsyncioTestCase):
    def upload(self, data):
        f = tempfile.SpooledTemporaryFile()
        self.addCleanup(f.close)
        f.write(data)
        f.seek(0)
        return f

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.s = api.Service(api.Store(self.tmp.name))
        self.responses = []
        self.calls = []

        async def fake(agent, msg, thread=None, **kwargs):
            self.calls.append((thread, msg))
            await agent.callback("thread", thread or "same")
            result = self.responses.pop(0)
            if result == "block":
                await asyncio.sleep(100)
            if kwargs.get("ephemeral"):
                return result
            return json.dumps(result)

        p = patch("app.extraction.service.Codex.run", fake)
        p.start()
        self.addCleanup(p.stop)

    async def asyncTearDown(self):
        await self.s.shutdown()
        self.tmp.cleanup()

    async def start(self, *actions, mode="cooperative"):
        self.responses.extend(actions)
        t = await api.create(
            UploadFile(self.upload(b"Study"), filename="x.md"), "", "default", mode, self.s
        )
        self.id = t["id"]
        self.assertNotIn("thread", t)
        return t

    async def finish(self):
        await self.s.jobs[self.id]
        return await api.get_task(self.id, self.s)

    async def act(self, t, op, **args):
        return await api.act(self.id, api.Action(rev=t["rev"], op=op, **args), self.s)

    async def test_question_restart_conflict_attachment(self):
        await self.start(dict(action="question", message="Boundary?", options=["Full"]))
        t = await self.finish()
        self.assertEqual(t["status"], "waiting")
        await self.s.shutdown()
        self.s = api.Service(api.Store(self.tmp.name))
        with self.assertRaises(HTTPException):
            await self.act(t, "message", text="Full", ref="stale")
        t = await api.supplement(
            self.id, UploadFile(self.upload(b"Evidence"), filename="s.csv"), self.s
        )
        self.responses.append(draft())
        await self.act(t, "message", text="Full", ref=t["question"]["id"])
        with self.assertRaises(HTTPException):
            await self.act(t, "message", text="again")
        ready = await self.finish()
        self.assertEqual(self.calls[-1][0], "same")
        self.assertIn("Evidence", self.calls[-1][1])
        self.assertIn("Boundary? → Full", self.calls[-1][1])
        self.assertEqual(ready["status"], "ready")
        self.assertTrue((Path(self.tmp.name) / self.id / "versions/1/project.json").is_file())
        stream = await api.events(self.id, self.s)
        self.assertIn('"ready"', await anext(stream.body_iterator))

    async def test_strict_and_offline(self):
        await self.start(
            dict(action="search", query="no network"),
            draft([dict(type="database", path="/plants/0/plant/interest_rate")]),
            draft(),
            mode="strict",
        )
        t = await self.finish()
        self.assertEqual(t["versions"][0]["provenance"], [])
        self.assertNotIn('"action":"search"', self.calls[0][1])
        with self.assertRaises(ValueError):
            proto.evidence(
                proto.TEMPLATE, [dict(type="external", path="/plants/0/plant/interest_rate")]
            )
        self.assertFalse(t["versions"][0]["project"]["analysis"]["monte_carlo"]["run"])

    async def test_cancel_retry_rules_and_revisions(self):
        t = await self.start("block")
        await asyncio.sleep(0.01)
        t = await self.act(t, "cancel", ref=t["job"])
        self.assertEqual(t["status"], "cancelled")
        self.responses.extend([draft(), "Generic rules"])
        await self.act(t, "retry")
        t = await self.finish()
        self.assertEqual((await self.act(t, "generate"))["text"], "Generic rules")
        edit = deepcopy(t["versions"][0]["project"])
        edit["plants"][0]["plant"]["interest_rate"] = 0.08
        for op in ("reject", "accept"):
            t = await self.act(t, "edit", project=edit)
            t = await self.act(t, op, ref=t["proposal"]["id"])
        self.assertEqual(len(t["versions"]), 2)
        t = await self.act(t, "restore", ref=t["versions"][0]["id"])
        t = await self.act(t, "accept", ref=t["proposal"]["id"])
        self.assertEqual(len(t["versions"]), 3)
        self.assertEqual(t["versions"][0]["project"], t["versions"][2]["project"])
        with patch("app.routers.paper.project_store.add_plant") as add:

            async def inline(fn, *args):
                return fn(*args)

            with patch("app.routers.extractions.asyncio.to_thread", inline):
                result = await self.act(t, "validate", selected=[0])
            self.assertTrue(result["calculated"])
            add.assert_not_called()
            await self.act(t, "import", selected=[0, 0])
            add.assert_called_once()

    async def test_chat_review_and_method(self):
        method = await api.save_method(
            api.Method(name="Rules", kind="Skill", text="Keep source units."), self.s
        )
        self.responses.append(draft())
        t = await api.create(
            UploadFile(self.upload(b"Study"), filename="x.md"),
            "",
            method["id"],
            "cooperative",
            self.s,
        )
        self.id = t["id"]
        t = await self.finish()
        self.assertIn("Keep source units.", self.calls[-1][1])
        await api.delete_method(method["id"], self.s)
        change = draft([{"type": "user_input", "path": "/plants/0/plant/interest_rate"}])
        change["project"]["plants"][0]["plant"]["interest_rate"] = 0.08
        self.responses.append(change)
        await self.act(t, "message", text="Use 8%")
        proposed = await self.finish()
        self.assertEqual(proposed["status"], "review")
        self.assertEqual(proposed["proposal"]["provenance"][0]["value"], 0.08)
        with self.assertRaises(HTTPException):
            await self.act(proposed, "accept", ref="wrong")
        rejected = await self.act(proposed, "reject", ref=proposed["proposal"]["id"])
        self.assertEqual(rejected["versions"], t["versions"])
        self.assertIn("Keep source units.", self.calls[-1][1])
        await api.remove(self.id, self.s)
        self.assertEqual((await api.history(self.s))["tasks"], [])

    async def test_scenario_proposal_and_auto_gate(self):
        from app.routers.scenarios import complete, Completion, Batch

        # Keep actual workbook import and engine execution in this isolated test loop.
        async def inline(fn, *args):
            return fn(*args)

        worker = patch("asyncio.to_thread", inline)
        worker.start()
        self.addCleanup(worker.stop)
        d = Path("examples/paper_cases/d01_co_plasma_electrolysis/scenario_test")
        project = json.loads((d / "base.json").read_text())
        reply = {**draft(), "project": project}
        await self.start(reply)
        t = await self.finish()
        settings = json.loads((d / "settings.json").read_text())
        settings["scenarios"] = settings["scenarios"][2:]
        for auto, blocked in [(False, False), (True, True), (True, False)]:
            settings["route_details"]["0"]["product_unit"] = "" if blocked else "kg"
            batch = Batch(paper_id=t["id"], version_id=t["versions"][-1]["id"], **settings)
            self.responses.append(reply)
            await complete(Completion(batch=batch, rev=t["rev"], autonomous=auto), self.s)
            t = await self.finish()
            if not auto or blocked:
                self.assertEqual(t["status"], "review")
                self.assertEqual(len(t["versions"]), 1)
                t = await self.act(t, "reject", ref=t["proposal"]["id"])
        self.assertEqual(len(t["versions"]), 2)
        self.assertEqual(t["versions"][-1]["scenario_settings"]["indices"], [0, 1])
        trials = t["versions"][-1]["validation"]["scenario_trials"]
        self.assertEqual([r["status"] for r in trials], ["completed"] * 2)

    def test_template(self):
        self.assertEqual(
            proto.TEMPLATE,
            json.loads(Path("examples/input_configs/case_study_1/project.json").read_text()),
        )
        with self.assertRaises(ValueError):
            proto.check({"plants": []})
