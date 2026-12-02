"""Files out of a session: the results CSV, the printable shortlist, a candidate's original resume."""

from pathlib import Path

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse

from app.api.deps import get_review_service, get_upload_dir
from app.api.errors import http_errors
from app.services.review import ReviewService

router = APIRouter(prefix="/screening", tags=["export"])


@router.get("/{session_id}/export")
def export_results(session_id: str, review: ReviewService = Depends(get_review_service)) -> StreamingResponse:
    """Results as CSV, ranked like the results screen."""
    with http_errors():
        csv_text = review.export_csv(session_id)
    response = StreamingResponse(iter([csv_text]), media_type="text/csv")
    response.headers["Content-Disposition"] = f"attachment; filename=screening_results_{session_id[:8]}.csv"
    return response


@router.get("/{session_id}/report", response_class=HTMLResponse)
def shortlist_report(session_id: str, review: ReviewService = Depends(get_review_service)) -> HTMLResponse:
    """One-page printable shortlist for the hiring manager."""
    with http_errors():
        return HTMLResponse(review.shortlist_report(session_id))


@router.get("/{session_id}/resume/{candidate_id}")
def get_resume_pdf(
    session_id: str,
    candidate_id: str,
    review: ReviewService = Depends(get_review_service),
    upload_dir: Path = Depends(get_upload_dir),
) -> FileResponse:
    """The original upload: PDFs open in the browser tab, Word files download."""
    with http_errors():
        resume = review.resume_file(session_id, candidate_id, upload_dir)
    return FileResponse(
        path=resume.path,
        media_type=resume.media_type,
        filename=resume.filename,
        content_disposition_type="inline",
    )
