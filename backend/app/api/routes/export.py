"""Files out of a session: the results CSV, the printable shortlist, a candidate's original resume."""

from pathlib import Path

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse, HTMLResponse, Response

from app.api.deps import get_review_service, get_upload_dir
from app.services.review import DOCX_MEDIA_TYPE, ReviewService

router = APIRouter(prefix="/screening", tags=["export"])


@router.get(
    "/{session_id}/export",
    response_class=Response,
    responses={200: {"description": "The results as CSV", "content": {"text/csv": {}}}},
)
def export_results(session_id: str, review: ReviewService = Depends(get_review_service)) -> Response:
    """Results as CSV, ranked like the results screen."""
    return Response(
        review.export_csv(session_id),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=screening_results_{session_id[:8]}.csv"},
    )


@router.get("/{session_id}/report", response_class=HTMLResponse)
def shortlist_report(session_id: str, review: ReviewService = Depends(get_review_service)) -> HTMLResponse:
    """One-page printable shortlist for the hiring manager."""
    return HTMLResponse(review.shortlist_report(session_id))


@router.get(
    "/{session_id}/resume/{candidate_id}",
    response_class=FileResponse,
    responses={
        200: {
            "description": "The original upload",
            "content": {"application/pdf": {}, DOCX_MEDIA_TYPE: {}},
        }
    },
)
def get_resume_pdf(
    session_id: str,
    candidate_id: str,
    review: ReviewService = Depends(get_review_service),
    upload_dir: Path = Depends(get_upload_dir),
) -> FileResponse:
    """The original upload: PDFs open in the browser tab, Word files download."""
    resume = review.resume_file(session_id, candidate_id, upload_dir)
    return FileResponse(
        path=resume.path,
        media_type=resume.media_type,
        filename=resume.filename,
        content_disposition_type="inline",
    )
