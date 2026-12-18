"""OpenPyTEA GUI - FastAPI Backend."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.routers import batch_results, regional_tea
from app.routers import equipment, plant, analysis, io, plots, project, paper, extractions, scenarios

@asynccontextmanager
async def lifespan(app):
    try:
        yield
    finally:
        if hasattr(app.state, "papers"):
            await app.state.papers.shutdown()
            del app.state.papers


app = FastAPI(lifespan=lifespan, title="OpenPyTEA GUI", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        # Vite dev server (npm run dev / start.sh / `tauri dev`)
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        # Packaged Tauri app (production build)
        "tauri://localhost",        # macOS, Linux
        "http://tauri.localhost",   # Windows (Tauri v2 default scheme)
        "https://tauri.localhost",  # Windows with useHttpsScheme: true
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(batch_results.router, prefix="/api", tags=["batch comparison"])
app.include_router(regional_tea.router, prefix="/api", tags=["regional TEA"])
app.include_router(equipment.router, prefix="/api/equipment", tags=["equipment"])
app.include_router(plant.router, prefix="/api/plant", tags=["plant"])
app.include_router(analysis.router, prefix="/api/analysis", tags=["analysis"])
app.include_router(io.router, prefix="/api/project", tags=["project"])
app.include_router(project.router, prefix="/api/project", tags=["project"])
app.include_router(paper.router, prefix="/api/paper", tags=["paper import"])
app.include_router(scenarios.router, prefix="/api", tags=["economic scenarios"])
app.include_router(extractions.router, prefix="/api", tags=["paper workbench"])
app.include_router(plots.router, prefix="/api/plots", tags=["plots"])


@app.get("/api/health")
def health():
    return {"status": "ok"}
