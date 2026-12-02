import os

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from sqlmodel import Session

from app.api.errors import http_errors
from app.config import settings
from app.db.engine import get_session
from app.repositories.candidates import CandidateRepository
from app.repositories.sessions import SessionRepository
from app.services.export import results_csv
from app.services.report import render_shortlist_html

router = APIRouter(prefix="/screening", tags=["export"])


@router.get("/{session_id}/export")
async def export_results(session_id: str, db: Session = Depends(get_session)) -> StreamingResponse:
    """Results as CSV, ranked like the results screen."""
    with http_errors():
        SessionRepository(db).get(session_id)
    csv_text = results_csv(CandidateRepository(db).list_ranked(session_id))
    response = StreamingResponse(iter([csv_text]), media_type="text/csv")
    response.headers["Content-Disposition"] = f"attachment; filename=screening_results_{session_id[:8]}.csv"
    return response


@router.get("/{session_id}/report", response_class=HTMLResponse)
async def shortlist_report(session_id: str, db: Session = Depends(get_session)) -> HTMLResponse:
    """One-page printable shortlist for the hiring manager."""
    with http_errors():
        session = SessionRepository(db).get(session_id)
    candidates = CandidateRepository(db).list_for_session(session_id)
    return HTMLResponse(render_shortlist_html(session, candidates))


@router.get("/{session_id}/resume/{candidate_id}")
async def get_resume_pdf(
    session_id: str, candidate_id: str, db: Session = Depends(get_session)
) -> FileResponse:
    """Serve the original PDF file for a candidate"""
    with http_errors():
        candidate = CandidateRepository(db).get_in_session(session_id, candidate_id)

    # Get the file path
    file_path = os.path.join(settings.UPLOAD_DIR, session_id, candidate.stored_filename or candidate.filename)

    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Resume file not found")

    if candidate.filename.lower().endswith(".docx"):
        media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        media_type = "application/pdf"
    # inline: PDFs open in the browser tab, Word files download
    return FileResponse(
        path=file_path, media_type=media_type, filename=candidate.filename, content_disposition_type="inline"
    )
