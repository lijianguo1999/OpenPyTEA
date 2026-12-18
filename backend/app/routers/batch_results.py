"""Read-only D01 demo. No job execution or access to arbitrary paths."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from typing import Literal
from fastapi import APIRouter, HTTPException, Response, Query
from typing import Annotated
from fastapi.responses import FileResponse

router = APIRouter(prefix="/batch-results/d01")
ROOT = Path(__file__).resolve().parents[3]
DB = ROOT / "finacial_scenerio/result_analysis/database/lcop_results.sqlite"
OUT = ROOT / "outputs/scenario-uq-batch/D01/2024"
FILES = {
    k: OUT / "excel" / (k + ".xlsx")
    for k in ("lcop_comparison", "economic_coverage", "uncertainty_analysis", "parameter_mapping")
}
FILES.update(
    report=OUT / "report.md", methodology=OUT / "methodology.md", dashboard=OUT / "dashboard.html"
)


Year = Annotated[int | None, Query(ge=2021, le=2024)]


def connect(year):
    path = DB if year is None else DB.with_name(f"lcop_results_{year}.sqlite")
    if not path.is_file():
        raise HTTPException(503, "D01 结果库尚未生成")
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    if db.execute("SELECT year FROM batch_runs").fetchone() != (year or 2024,):
        db.close()
        raise HTTPException(503, "情景年份不一致")
    return closing(db)


@router.get("")
def results(
    status: Literal["primary", "proxy", "exploratory", "missing"] | None = None, year: Year = None
):
    with connect(year) as db:
        meta = json.loads(db.execute("SELECT metadata FROM batch_runs").fetchone()[0])
        rows = db.execute(
            "SELECT payload FROM regions WHERE (? IS NULL OR status=?) ORDER BY id",
            (status, status),
        )
        payload = (
            json.dumps(meta, ensure_ascii=False)[:-1]
            + ',"regions":['
            + ",".join(r[0] for r in rows)
            + "]}"
        )
    return Response(payload, media_type="application/json")


@router.get("/regions/{code}")
def details(code: str, year: Year = None):
    with connect(year) as db:
        row = db.execute("SELECT payload FROM regions WHERE id=?", (code,)).fetchone()
    if not row:
        raise HTTPException(404, "未知地区")
    return Response(row[0], media_type="application/json")


@router.get("/export/{key}")
def download(key: str, year: Year = None):
    file = FILES.get(key)
    if year is not None:
        folder = ROOT / "outputs/scenario-uq-annual/D01" / str(year)
        if key == "archive":
            file = folder / f"D01-{year}.zip"
        elif file:
            file = folder / file.relative_to(OUT)
    if not file or not file.is_file():
        raise HTTPException(404, "文件不存在")
    return FileResponse(
        file, filename=f"D01-{year}-{file.name}" if year and key != "archive" else file.name
    )
