"""Run the paper API and retain the GUI routers used by other screens."""
from contextlib import asynccontextmanager
from fastapi import FastAPI

from main import router, health, lifespan as paper_lifespan
from app.main import app as gui


@asynccontextmanager
async def lifespan(app):
    async with paper_lifespan(app), gui.router.lifespan_context(gui):
        gui.state.paper_jobs = app.state.jobs
        yield


app = FastAPI(lifespan=lifespan)
app.include_router(router)
app.get("/api/health")(health)
app.mount("/", gui)
