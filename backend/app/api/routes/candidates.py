"""Candidates in a session: intake (upload, past applicants), detail, review, interview questions."""

from fastapi import APIRouter, Depends, File, UploadFile

from app.api.deps import get_intake_service, get_interview_service, get_review_service
from app.api.errors import http_errors
from app.api.schemas import (
    CandidateDetail,
    ImportReport,
    InterviewQuestionsResponse,
    ReviewState,
    ReviewUpdate,
    UploadReport,
)
from app.services.intake import IncomingFile, IntakeService
from app.services.interview import InterviewService
from app.services.review import ReviewService

router = APIRouter(prefix="/screening", tags=["candidates"])


@router.post("/{session_id}/upload", response_model=UploadReport)
def upload_resumes(
    session_id: str,
    files: list[UploadFile] = File(...),
    intake: IntakeService = Depends(get_intake_service),
) -> UploadReport:
    max_bytes = intake.max_upload_mb * 1024 * 1024
    # Lazy: each file is read (one byte past the cap, so oversize shows) only when the service
    # reaches it, after the session checks; one file's bytes are held at a time
    incoming = (IncomingFile(f.filename or "", f.file.read(max_bytes + 1)) for f in files)
    with http_errors():
        return intake.upload(session_id, incoming)


@router.post("/{session_id}/import-past", response_model=ImportReport)
def import_past_applicants(
    session_id: str, intake: IntakeService = Depends(get_intake_service)
) -> ImportReport:
    """Copy applicants (text + file) from other sessions into this one, skipping duplicate text."""
    with http_errors():
        return intake.import_past(session_id)


@router.get("/{session_id}/candidate/{candidate_id}", response_model=CandidateDetail)
def get_candidate_detail(
    session_id: str, candidate_id: str, review: ReviewService = Depends(get_review_service)
) -> CandidateDetail:
    with http_errors():
        return review.candidate_detail(session_id, candidate_id)


@router.patch("/{session_id}/candidate/{candidate_id}", response_model=ReviewState)
def update_candidate_review(
    session_id: str,
    candidate_id: str,
    request: ReviewUpdate,
    review: ReviewService = Depends(get_review_service),
) -> ReviewState:
    with http_errors():
        return review.update_review(session_id, candidate_id, request)


@router.post(
    "/{session_id}/candidate/{candidate_id}/interview-questions", response_model=InterviewQuestionsResponse
)
async def suggest_interview_questions(
    session_id: str, candidate_id: str, interview: InterviewService = Depends(get_interview_service)
) -> InterviewQuestionsResponse:
    with http_errors():
        questions = await interview.suggest(session_id, candidate_id)
    return InterviewQuestionsResponse(questions=questions)
