"""Screening sessions: create with drafted criteria, refine, run, read results, delete."""

from pathlib import Path

from fastapi import APIRouter, Depends

from app.api.deps import (
    get_criteria_service,
    get_processing_service,
    get_review_service,
    get_upload_dir,
    get_worker,
)
from app.api.errors import http_errors
from app.api.schemas import (
    CriteriaRefinementRequest,
    CriteriaRefinementResponse,
    ResultsView,
    RunRequested,
    SessionCreate,
    SessionDeleted,
    SessionDetail,
    SessionResponse,
    SessionSummary,
)
from app.domain.enums import SessionStatus
from app.services.criteria import CriteriaService
from app.services.processing import ProcessingService
from app.services.review import ReviewService
from app.workers.job_worker import JobWorker

router = APIRouter(prefix="/screening", tags=["screening"])


@router.get("/sessions", response_model=list[SessionSummary])
def list_sessions(review: ReviewService = Depends(get_review_service)) -> list[SessionSummary]:
    return review.list_sessions()


@router.post("/start", response_model=SessionResponse)
async def start_screening(
    request: SessionCreate, criteria: CriteriaService = Depends(get_criteria_service)
) -> SessionResponse:
    with http_errors(llm_status=500, llm_detail="Criteria generation failed: {}"):
        s = await criteria.start(request)
    return SessionResponse(
        id=s.id,
        status=s.status,
        created_at=s.created_at,
        criteria_human_readable=s.criteria_human_readable,
        criteria_json=s.criteria,
        total_resumes=s.total_resumes,
        processed_count=s.processed_count,
        qualified_count=s.qualified_count,
    )


@router.get("/{session_id}", response_model=SessionDetail)
def get_screening_session(
    session_id: str, review: ReviewService = Depends(get_review_service)
) -> SessionDetail:
    with http_errors():
        return review.get_session(session_id)


@router.delete("/{session_id}", response_model=SessionDeleted)
def delete_screening_session(
    session_id: str,
    review: ReviewService = Depends(get_review_service),
    upload_dir: Path = Depends(get_upload_dir),
) -> SessionDeleted:
    with http_errors():
        review.delete_session(session_id, upload_dir)
    return SessionDeleted(deleted=session_id)


@router.post("/{session_id}/criteria/refine", response_model=CriteriaRefinementResponse)
async def refine_session_criteria(
    session_id: str,
    request: CriteriaRefinementRequest,
    criteria: CriteriaService = Depends(get_criteria_service),
) -> CriteriaRefinementResponse:
    feedback = request.feedback or request.paste_criteria or ""
    with http_errors(llm_status=500):
        s, changes = await criteria.refine(session_id, feedback, pasted=not request.feedback)
    return CriteriaRefinementResponse(
        criteria_human_readable=s.criteria_human_readable or "",
        criteria_json=s.criteria or {},
        changes_made=changes,
        needs_reprocess=s.status == SessionStatus.CRITERIA_UPDATED,
    )


@router.post("/{session_id}/process", response_model=RunRequested)
def process_resumes(
    session_id: str,
    processing: ProcessingService = Depends(get_processing_service),
    worker: JobWorker = Depends(get_worker),
) -> RunRequested:
    with http_errors():
        run = processing.request_run(session_id)  # commits the job; a second request gets 409
    worker.wake()
    return run


@router.get("/{session_id}/results", response_model=ResultsView)
def get_results(session_id: str, review: ReviewService = Depends(get_review_service)) -> ResultsView:
    with http_errors():
        return review.results(session_id)
