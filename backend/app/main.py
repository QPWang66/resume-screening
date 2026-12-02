"""The app factory. `uvicorn app.main:app` serves the API and the built UI from one process."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.errors import register_exception_handlers
from app.api.middleware import RequestIdMiddleware
from app.api.routes import candidates, export, health, sessions
from app.api.routes import settings as settings_routes
from app.core.config import Settings
from app.core.logging import configure_logging, install_record_factory
from app.db.engine import make_engine
from app.db.migrate import upgrade_database
from app.llm.registry import LLMRegistry
from app.services.scoring import ScoringRunner
from app.workers.job_worker import JobWorker

# Built UI (npm run build), so START.bat needs one server and no Node
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings if settings is not None else Settings()
    # Before anything can log: every record carries request_id, even ones emitted before startup
    install_record_factory()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.LOG_LEVEL)
        engine = make_engine(settings.DATABASE_URL)
        upgrade_database(engine)
        app.state.engine = engine
        # LLM settings saved from the app sit next to the database (data/ is never committed)
        app.state.llm = LLMRegistry(settings, Path(settings.UPLOAD_DIR).parent / "llm_settings.json")
        # Scoring runs here, on the server's loop; queued and interrupted runs resume on start
        runner = ScoringRunner(engine, app.state.llm, settings.SCORING_CONCURRENCY)
        app.state.worker = JobWorker(engine, runner, settings.JOB_MAX_ATTEMPTS)
        await app.state.worker.start()
        try:
            yield
        finally:
            # Running jobs stay `running` in the database and are re-queued on the next start
            await app.state.worker.stop()
            engine.dispose()

    app = FastAPI(title=settings.PROJECT_NAME, version=settings.VERSION, lifespan=lifespan)
    app.state.settings = settings

    # CORS: any localhost port (the Vite dev server picks the next free one)
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"http://(localhost|127\.0\.0\.1):\d+",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],  # so the UI can quote it in a bug report
    )
    # Added last so it is outermost: the request ID is set before CORS and routes run
    app.add_middleware(RequestIdMiddleware)

    register_exception_handlers(app)
    for module in (sessions, candidates, export, settings_routes):
        app.include_router(module.router, prefix=settings.API_PREFIX)
    app.include_router(health.router)

    # Mounted last: API routes win
    if FRONTEND_DIST.is_dir():
        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
    return app


app = create_app()
