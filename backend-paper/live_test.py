"""Opt-in test that submits the bundled BREX PDF to the configured Codex provider."""
import asyncio
import os
from pathlib import Path
import shutil
import tempfile

import httpx

from main import app
from openpytea.io import run_openpytea

ROOT = Path(__file__).resolve().parents[1]


async def main():
    pdf = ROOT / "frontend-paper/public/paper/ssrn-7757180.pdf"
    api = "/api/paper-projects"
    with tempfile.TemporaryDirectory(prefix="tea-live-") as d:
        os.environ["OPENPYTEA_PAPER_JOBS"] = d
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://local",
            headers={"X-OpenPyTEA":"paper"}
        ) as client:
            response = await client.post(api, files={"file": (pdf.name, pdf.read_bytes())})
            task = response.raise_for_status().json()
            key = api + "/" + task["id"]
            rev = 0
            while task["status"] == "running":
                if rev != task["rev"]:
                    print(task["progress"], flush=True)
                    rev = task["rev"]
                await asyncio.sleep(1)
                task = (await client.get(key)).raise_for_status().json()
            if task["status"] != "completed":
                raise RuntimeError((task["progress"], task["messages"]))
            response = (await client.get(key + "/project.json")).raise_for_status()
            version = task["versions"][-1]
            assert response.json() == version["project"]
            out = ROOT / "outputs" / ("paper-analysis-" + task["id"])
            shutil.copytree(Path(d) / task["id"] / version["id"], out)
            assert response.content == (out / "project.json").read_bytes()
            runs = run_openpytea(out / "project.json", out / "results")
            assert len(runs["plants"]) == len(version["project"]["plants"])
            print(out, version["validation"])


if __name__ == "__main__":
    asyncio.run(main())
