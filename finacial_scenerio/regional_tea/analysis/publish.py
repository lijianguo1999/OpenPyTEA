"""Immutable per-run data with a separately retryable export stage."""
import hashlib, json, sqlite3
from pathlib import Path
from contextlib import closing
from tempfile import TemporaryDirectory
from .. import OUT, ROOT
from .readers import read, regional, legacy
from .costs import reconcile

DB = OUT / "analysis.sqlite"
BASE = OUT / "analysis"
VERSION = 1


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def connection():
    OUT.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(DB, timeout=60)
    db.row_factory = sqlite3.Row
    db.executescript(
        """
    CREATE TABLE IF NOT EXISTS analysis_runs(analysis_id TEXT PRIMARY KEY,source,run_id,paper,year,samples,seed,regions,version,status,created DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS routes(analysis_id,route_id,info,PRIMARY KEY(analysis_id,route_id));
    CREATE TABLE IF NOT EXISTS region_routes(analysis_id,region_id,route_id,status,metrics,PRIMARY KEY(analysis_id,region_id,route_id));
    CREATE TABLE IF NOT EXISTS statistics(analysis_id,region_id,route_id,experiment,mean,std,cv,p05,p50,p95,n,PRIMARY KEY(analysis_id,region_id,route_id,experiment));
    CREATE TABLE IF NOT EXISTS comparisons(analysis_id,region_id,experiment,route_a,route_b,lower,ties,p05,p50,p95,PRIMARY KEY(analysis_id,region_id,experiment,route_a,route_b));
    CREATE TABLE IF NOT EXISTS parameters(analysis_id,region_id,route_id,parameter_id,match,value,unit,audit,PRIMARY KEY(analysis_id,region_id,route_id,parameter_id));
    CREATE TABLE IF NOT EXISTS artifacts(analysis_id,kind,path,size,sha256,PRIMARY KEY(analysis_id,kind));
    """
    )
    return db


def register_files(db, uid, files):
    for key, f in files.items():
        db.execute(
            "INSERT OR REPLACE INTO artifacts VALUES (?,?,?,?,?)",
            (
                uid,
                key,
                str(f.relative_to(ROOT)),
                f.stat().st_size,
                hashlib.sha256(f.read_bytes()).hexdigest(),
            ),
        )


def catalog():
    if not DB.exists():
        return []
    with closing(connection()) as db:
        return [dict(r) for r in db.execute("SELECT * FROM analysis_runs ORDER BY rowid DESC")]


def index(d):
    d = {k: v for k, v in d.items() if k != "analysis_id"}
    d["version"] = VERSION
    uid = hashlib.sha256(encode(d).encode()).hexdigest()[:32]
    d["analysis_id"] = uid
    folder = BASE / uid
    BASE.mkdir(parents=True, exist_ok=True)
    with closing(connection()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("select 1 from analysis_runs where analysis_id=?", (uid,)).fetchone():
            # Restore a missing snapshot without invalidating already published files.
            folder.mkdir(exist_ok=True)
            path = folder / "data.json"
            if not path.exists() or path.read_text(encoding="utf8") != encode(d):
                tmp = folder / "data.tmp"
                tmp.write_text(encode(d), encoding="utf8")
                tmp.replace(path)
                register_files(db, uid, {"data": path})
            return uid
        db.execute(
            "insert into analysis_runs values (?,?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)",
            (
                uid,
                d["source"],
                d["run"],
                d["paper"],
                d["year"],
                d["samples"],
                d["seed"],
                len(d["regions"]),
                VERSION,
                "ready" if d["source"] != "regional" else "analyzed",
            ),
        )
        for t in d["routes"]:
            db.execute("insert into routes values(?,?,?)", (uid, t["id"], encode(t)))
        for r in d["regions"]:
            for x in r["rows"]:
                key = (uid, r["id"], x["route"])
                reconcile(sum(x["cost"].values()), x["stats"]["E0"]["mean"], "成本")
                for k in ("shares", "drivers", "coverage"):
                    if x[k] and abs(sum(x[k].values()) - 1) > 1e-8:
                        raise ValueError(k)
                db.execute(
                    "insert into region_routes values(?,?,?,?,?)",
                    (
                        *key,
                        x["status"],
                        encode(
                            {
                                k: x[k]
                                for k in (
                                    "cost",
                                    "coverage",
                                    "shares",
                                    "drivers",
                                    "attribution",
                                    "waterfall",
                                )
                            }
                        ),
                    ),
                )
                for e, s in x["stats"].items():
                    db.execute(
                        "insert into statistics values(?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            *key,
                            e,
                            s["mean"],
                            s["std"],
                            s["cv"],
                            s["p05"],
                            s["p50"],
                            s["p95"],
                            s["n"],
                        ),
                    )
                for m in x["params"]:
                    db.execute(
                        "insert into parameters values(?,?,?,?,?,?,?,?)",
                        (*key, m["key"], m["match"], m["value"], m["unit"], encode(m)),
                    )
            for pair in r["comparisons"]:
                for e, s in pair["stats"].items():
                    db.execute(
                        "insert into comparisons values(?,?,?,?,?,?,?,?,?,?)",
                        (
                            uid,
                            r["id"],
                            e,
                            pair["a"],
                            pair["b"],
                            s["probability"],
                            s["ties"],
                            s["p05"],
                            s["p50"],
                            s["p95"],
                        ),
                    )
        folder.mkdir(exist_ok=True)
        tmp = folder / "data.tmp"
        tmp.write_text(encode(d), encoding="utf8")
        tmp.replace(folder / "data.json")
        files = {"data": folder / "data.json"}
        if d["source"] == "regional":
            raw = OUT / d["paper"] / str(d["year"]) / d["run"]
            files.update(
                {
                    f.stem: f
                    for f in raw.iterdir()
                    if f.name
                    in (
                        "results.json",
                        "economic_profile.json",
                        "scenario_profile.json",
                        "summary.csv",
                    )
                }
            )
        else:
            raw = (
                ROOT
                / "outputs"
                / ("scenario-uq-annual" if d["source"] == "annual" else "scenario-uq-batch")
                / "D01"
                / str(d["year"])
            )
            files.update(
                {
                    f.stem: f
                    for f in [
                        raw / "report.md",
                        raw / "methodology.md",
                        raw / "dashboard.html",
                        *(raw / "excel").glob("*.xlsx"),
                    ]
                    if f.is_file()
                }
            )
            files["archive"] = raw / f"D01-{d['year']}.zip"
        register_files(db, uid, files)
    return uid


def export(uid):
    from .exports import build

    folder = BASE / uid
    d = read(folder / "data.json")
    if d["source"] != "regional":
        return
    try:
        with TemporaryDirectory(dir=folder) as temp:
            files = build(d, Path(temp))
            dest = folder / "exports"
            dest.mkdir(exist_ok=True)
            with closing(connection()) as db, db:
                final = {}
                for key, path in files.items():
                    final[key] = path.replace(dest / path.name)
                register_files(db, uid, final)
                db.execute("update analysis_runs set status='ready' where analysis_id=?", (uid,))
    except Exception:
        with closing(connection()) as db, db:
            db.execute(
                "update analysis_runs set status='export_failed' where analysis_id=? and status!='ready'",
                (uid,),
            )
        raise


def analyze(folder):
    return index(regional(folder))
