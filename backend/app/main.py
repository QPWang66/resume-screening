from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.deps import get_llm
from app.api.middleware import RequestIdMiddleware
from app.config import settings
from app.core.logging import configure_logging
from app.db.engine import engine
from app.db.migrate import upgrade_database
from app.llm.registry import LLMRegistry
from app.services.scoring import ScoringRunner
from app.workers.job_worker import JobWorker


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    configure_logging(settings.LOG_LEVEL)
    upgrade_database(engine)
    # LLM settings saved from the app sit next to the database (data/ is never committed)
    app.state.llm = LLMRegistry(settings, Path(settings.UPLOAD_DIR).parent / "llm_settings.json")
    # Scoring runs here, on the server's loop; queued and interrupted runs resume on start
    runner = ScoringRunner(engine, app.state.llm, settings.SCORING_CONCURRENCY)
    app.state.worker = JobWorker(engine, runner, settings.JOB_MAX_ATTEMPTS)
    await app.state.worker.start()
    yield
    # Shutdown: running jobs stay `running` in the database and are re-queued on the next start
    await app.state.worker.stop()


app = FastAPI(title=settings.PROJECT_NAME, version=settings.VERSION, lifespan=lifespan)

# Routers
from app.api import config, export, screening

app.include_router(screening.router, prefix=settings.API_PREFIX)
app.include_router(export.router, prefix=settings.API_PREFIX)
app.include_router(config.router, prefix=settings.API_PREFIX)

# CORS - any localhost port (Vite dev server picks the next free one)
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1):\d+",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Added last so it is outermost: request ID is set before CORS and routes run.
app.add_middleware(RequestIdMiddleware)


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.get("/status/llm")
async def llm_status(llm: LLMRegistry = Depends(get_llm)):
    return (await llm.health()).model_dump(exclude_none=True)


# Built UI (npm run build), so START.bat needs one server and no Node. Mounted last: API routes win.
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
