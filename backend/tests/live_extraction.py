"""Optional integration check. Uses the configured local account and public BREX paper."""
import asyncio
import tempfile
from pathlib import Path
from fastapi import UploadFile
from app.routers.extractions import Service, Store, create, act, Action


async def run():
    root = Path(tempfile.mkdtemp(prefix="tea-live-"))
    print(root, flush=True)
    s = Service(Store(root))
    paper = Path("examples/input_configs/case_brex/ssrn-7757180.pdf")
    with paper.open("rb") as f:
        t = await create(
            UploadFile(f, filename=paper.name), "按完整路线族提取，无法证实的留空。", "default", "auto", s
        )

    async def wait():
        await s.jobs[t["id"]]
        result = s.store.get(t["id"])
        print(result["status"], result["progress"], flush=True)
        return result

    result = await wait()
    if result.get("proposal"):
        await act(t["id"], Action(op="accept", rev=result["rev"], ref=result["proposal"]["id"]), s)
        result = s.store.get(t["id"])
    assert len(result["versions"][-1]["project"]["plants"]) == 3
    version = result["versions"][-1]
    print([p["name"] for p in version["project"]["plants"]], len(version["provenance"]), flush=True)
    await act(
        t["id"], Action(op="message", rev=result["rev"], text="仅用一句话说明为什么选择这些路线，不修改结果，不检索。"), s
    )
    follow = await wait()
    assert follow["thread"] == result["thread"] and follow["status"] == "ready"
    print(follow["messages"][-1], flush=True)


if __name__ == "__main__":
    asyncio.run(run())
