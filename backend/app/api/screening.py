from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, UploadFile
from sqlmodel import Session

from app.api.deps import get_llm
from app.api.errors import http_errors
from app.api.schemas import (
    CandidateDetail,
    CriteriaRefinementRequest,
    CriteriaRefinementResponse,
    ImportReport,
    InterviewQuestionsResponse,
    ResultsView,
    ReviewState,
    ReviewUpdate,
    RunRequested,
    SessionCreate,
    SessionDeleted,
    SessionDetail,
    SessionResponse,
    SessionSummary,
    UploadReport,
)
from app.config import settings
from app.db.engine import get_session
from app.domain.enums import SessionStatus
from app.llm.registry import LLMRegistry
from app.repositories.jobs import JobRepository
from app.services.batch_processor import process_session_background
from app.services.criteria import CriteriaService
from app.services.intake import IncomingFile, IntakeService
from app.services.interview import InterviewService
from app.services.processing import ProcessingService
from app.services.review import ReviewService

router = APIRouter(prefix="/screening", tags=["screening"])


def _review(db: Session) -> ReviewService:
    return ReviewService(db, settings)


def _intake(db: Session) -> IntakeService:
    return IntakeService(db, Path(settings.UPLOAD_DIR), settings.MAX_UPLOAD_MB)


@router.get("/sessions", response_model=list[SessionSummary])
async def list_sessions(db: Session = Depends(get_session)) -> list[SessionSummary]:
    return _review(db).list_sessions()


@router.get("/{session_id}", response_model=SessionDetail)
async def get_screening_session(session_id: str, db: Session = Depends(get_session)) -> SessionDetail:
    with http_errors():
        return _review(db).get_session(session_id)


@router.delete("/{session_id}", response_model=SessionDeleted)
async def delete_screening_session(session_id: str, db: Session = Depends(get_session)) -> SessionDeleted:
    with http_errors():
        _review(db).delete_session(session_id, Path(settings.UPLOAD_DIR))
    return SessionDeleted(deleted=session_id)


@router.post("/start", response_model=SessionResponse)
async def start_screening(
    request: SessionCreate, db: Session = Depends(get_session), llm: LLMRegistry = Depends(get_llm)
) -> SessionResponse:
    with http_errors(llm_status=500, llm_detail="Criteria generation failed: {}"):
        s = await CriteriaService(db, llm).start(request)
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


@router.post("/{session_id}/upload", response_model=UploadReport)
async def upload_resumes(
    session_id: str, files: list[UploadFile] = File(...), db: Session = Depends(get_session)
) -> UploadReport:
    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    # Lazy: each file is read (one byte past the cap, so oversize shows) only when the service
    # reaches it, after the session checks; one file's bytes are held at a time
    incoming = (IncomingFile(f.filename or "", f.file.read(max_bytes + 1)) for f in files)
    with http_errors():
        return _intake(db).upload(session_id, incoming)


@router.post("/{session_id}/import-past", response_model=ImportReport)
async def import_past_applicants(session_id: str, db: Session = Depends(get_session)) -> ImportReport:
    """Copy applicants (text + file) from other sessions into this one, skipping duplicate text."""
    with http_errors():
        return _intake(db).import_past(session_id)


@router.post("/{session_id}/criteria/refine", response_model=CriteriaRefinementResponse)
async def refine_session_criteria(
    session_id: str,
    request: CriteriaRefinementRequest,
    db: Session = Depends(get_session),
    llm: LLMRegistry = Depends(get_llm),
) -> CriteriaRefinementResponse:
    feedback = request.feedback or request.paste_criteria or ""
    with http_errors(llm_status=500):
        s, changes = await CriteriaService(db, llm).refine(session_id, feedback, pasted=not request.feedback)
    return CriteriaRefinementResponse(
        criteria_human_readable=s.criteria_human_readable or "",
        criteria_json=s.criteria or {},
        changes_made=changes,
        needs_reprocess=s.status == SessionStatus.CRITERIA_UPDATED,
    )


@router.post("/{session_id}/process", response_model=RunRequested)
async def process_resumes(
    session_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_session),
    llm: LLMRegistry = Depends(get_llm),
) -> RunRequested:
    with http_errors():
        run = ProcessingService(db, JobRepository(db)).request_run(session_id)
    background_tasks.add_task(process_session_background, session_id, llm)
    return run


@router.get("/{session_id}/results", response_model=ResultsView)
async def get_results(session_id: str, db: Session = Depends(get_session)) -> ResultsView:
    with http_errors():
        return _review(db).results(session_id)


@router.get("/{session_id}/candidate/{candidate_id}", response_model=CandidateDetail)
async def get_candidate_detail(
    session_id: str, candidate_id: str, db: Session = Depends(get_session)
) -> CandidateDetail:
    with http_errors():
        return _review(db).candidate_detail(session_id, candidate_id)


@router.post(
    "/{session_id}/candidate/{candidate_id}/interview-questions", response_model=InterviewQuestionsResponse
)
async def suggest_interview_questions(
    session_id: str,
    candidate_id: str,
    db: Session = Depends(get_session),
    llm: LLMRegistry = Depends(get_llm),
) -> InterviewQuestionsResponse:
    with http_errors():
        questions = await InterviewService(db, llm).suggest(session_id, candidate_id)
    return InterviewQuestionsResponse(questions=questions)


@router.patch("/{session_id}/candidate/{candidate_id}", response_model=ReviewState)
async def update_candidate_review(
    session_id: str, candidate_id: str, request: ReviewUpdate, db: Session = Depends(get_session)
) -> ReviewState:
    with http_errors():
        return _review(db).update_review(session_id, candidate_id, request)
