"""FastAPI dependencies: what `create_app` put on app.state, and one provider per service."""

from collections.abc import Iterator
from pathlib import Path
from typing import cast

from fastapi import Depends, Request
from sqlalchemy import Engine
from sqlmodel import Session

from app.core.config import Settings
from app.db.engine import session_scope
from app.llm.registry import LLMRegistry
from app.repositories.jobs import JobRepository
from app.services.criteria import CriteriaService
from app.services.intake import IntakeService
from app.services.interview import InterviewService
from app.services.processing import ProcessingService
from app.services.review import ReviewService
from app.workers.job_worker import JobWorker


def get_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def get_db(request: Request) -> Iterator[Session]:
    """One session per request, from the app's engine (read at call time, so tests can swap it)."""
    with session_scope(cast(Engine, request.app.state.engine)) as session:
        yield session


def get_llm(request: Request) -> LLMRegistry:
    return cast(LLMRegistry, request.app.state.llm)


def get_worker(request: Request) -> JobWorker:
    return cast(JobWorker, request.app.state.worker)


def get_upload_dir(settings: Settings = Depends(get_settings)) -> Path:
    return Path(settings.UPLOAD_DIR)


def get_criteria_service(
    db: Session = Depends(get_db), llm: LLMRegistry = Depends(get_llm)
) -> CriteriaService:
    return CriteriaService(db, llm)


def get_intake_service(
    db: Session = Depends(get_db), settings: Settings = Depends(get_settings)
) -> IntakeService:
    return IntakeService(db, Path(settings.UPLOAD_DIR), settings.MAX_UPLOAD_MB)


def get_processing_service(db: Session = Depends(get_db)) -> ProcessingService:
    return ProcessingService(db, JobRepository(db))


def get_review_service(
    db: Session = Depends(get_db), settings: Settings = Depends(get_settings)
) -> ReviewService:
    return ReviewService(db, settings)


def get_interview_service(
    db: Session = Depends(get_db), llm: LLMRegistry = Depends(get_llm)
) -> InterviewService:
    return InterviewService(db, llm)
