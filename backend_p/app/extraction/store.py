"""Local, single-worker extraction store. SQLite is authoritative for revisions."""
import json
import os
import sqlite3
import time
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from .protocol import dump


def uid():
    return uuid4().hex


class Store:
    def __init__(self, path=None):
        self.root = Path(
            path or os.getenv("OPENPYTEA_PAPERS") or Path.home() / ".openpytea" / "papers"
        ).resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.db = sqlite3.connect(self.root / "papers.sqlite", isolation_level=None)
        self.db.executescript(
            """
        CREATE TABLE IF NOT EXISTS records (
          id TEXT PRIMARY KEY, kind TEXT, owner TEXT, updated REAL, data TEXT
        );
        """
        )
        for run in self.list("scenario"):
            if run["status"] == "running":
                run.update(
                    status="failed",
                    progress="Interrupted by restart. Retry unfinished combinations.",
                )
                self.save(run, "scenario")
        for t in self.list("paper"):
            if t["status"] == "running":
                t.update(status="failed", progress="Interrupted by restart. Retry to continue.")
                self.save(t)

    def get(self, id, kind="paper"):
        row = self.db.execute(
            "SELECT data FROM records WHERE id=? AND kind=?", (id, kind)
        ).fetchone()
        if not row:
            raise HTTPException(404, "Record not found")
        return json.loads(row[0])

    def list(self, kind):
        return [
            json.loads(row[0])
            for row in self.db.execute(
                "SELECT data FROM records WHERE kind=? ORDER BY updated DESC", (kind,)
            )
        ]

    def save(self, t, kind="paper"):
        if kind == "paper":
            t["rev"] = t.get("rev", 0) + 1
            root = self.root / t["id"]
            root.mkdir(exist_ok=True)
            if t["versions"]:
                v = t["versions"][-1]
                d = root / "versions" / str(len(t["versions"]))
                if not d.exists():
                    d.parent.mkdir(exist_ok=True)
                    temp = root / uid()
                    temp.mkdir()
                    for key in ("project", "validation", "provenance"):
                        (temp / (key + ".json")).write_text(dump(v[key]), encoding="utf8")
                    (temp / "missing_inputs.md").write_text(v["report"], encoding="utf8")
                    temp.rename(d)
            (root / "TASK.md").write_text(
                f"# {t['file']}\n\n{t['instructions']}\n\nMode {t['mode']} · v{len(t['versions'])}\n\n"
                + "\n".join("- " + s for s in t["decisions"]),
                encoding="utf8",
            )
        self.db.execute(
            "INSERT OR REPLACE INTO records VALUES(?,?,?,?,?)",
            (t["id"], kind, "local", time.time(), dump(t)),
        )
        return t

    def delete(self, id, kind):
        self.db.execute("DELETE FROM records WHERE id=? AND kind=?", (id, kind))
