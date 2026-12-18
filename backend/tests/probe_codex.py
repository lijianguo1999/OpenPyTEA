"""Optional live probe using the configured local Codex account."""
import asyncio
import tempfile
from pathlib import Path

from app.extraction.codex import Codex


async def run():
    async def cb(kind, data):
        print(kind, data if kind == "item" else "received", flush=True)
        if kind == "questions":
            return {q["id"]: {"answers": ["Orchid"]} for q in data}

    with tempfile.TemporaryDirectory() as tmp:
        a = Codex(Path(tmp), cb)
        answer = await a.run(
            "We selected Orchid. Return only a JSON object with question and options fields asking for my choice of 8% or 10% interest rate. Do not use tools."
        )
        assert "question" in answer, answer[:100]
        b = Codex(Path(tmp), cb)
        answer = await b.run(
            "My confirmed choice is 8%. What was the flower selected in the preceding turn? Return the selected flower only.",
            a.thread,
        )
        print(
            "resumed",
            a.thread == b.thread,
            "memory",
            "orchid" in answer.lower(),
            "web calls",
            b.searches,
            answer[:150],
            flush=True,
        )
        assert a.thread == b.thread and "orchid" in answer.lower()
        c = Codex(Path(tmp), cb)
        started = asyncio.Event()

        async def stop(kind, data):
            if kind == "turn":
                started.set()

        c.callback = stop
        task = asyncio.create_task(c.run("Write a paragraph about process economics.", a.thread))
        await asyncio.wait_for(started.wait(), 60)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            assert c.interrupt_sent and c.proc.returncode is not None
            print("cancel sent and local server stopped")
        else:
            raise AssertionError("Expected cancellation")
        d = Codex(Path(tmp), cb)
        answer = await d.run("Return only the selected flower.", a.thread)
        assert "orchid" in answer.lower()
        print("continued after cancellation")
        e = Codex(Path(tmp), cb)
        assert await e.run("Write one short instruction on reporting units.", ephemeral=True)
        print("ephemeral generation succeeded")


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(run(), 240))
