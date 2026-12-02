import json
import logging
import os
import re
import shutil
from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from sqlmodel import Session, func, select

from app.config import settings
from app.database import get_session
from app.models.candidate import Candidate
from app.models.session import CriteriaConversation, ScreeningSession
from app.schemas.common import (
    CandidateDetailResponse,
    CandidateReviewUpdate,
    CriteriaRefinementRequest,
    CriteriaRefinementResponse,
    SessionCreate,
    SessionResponse,
)
from app.services.batch_processor import clear_scoring_failed, process_session_background
from app.services.dedupe import text_fingerprint
from app.services.evidence import unverified_quotes
from app.services.llm.criteria import generate_criteria, refine_criteria
from app.services.llm.interview import generate_interview_questions
from app.services.pdf_extractor import extract_text_from_docx, extract_text_from_pdf
from app.services.redact import redact_pii

router = APIRouter(prefix="/screening", tags=["screening"])
logger = logging.getLogger(__name__)

_ROLE_PATTERN = re.compile(
    r"\b(?:seeking|hiring|looking for)\s+an?\s+(.{3,60}?)\s+(?:to|who|for|with|that)\b", re.I
)
_GENERIC_HEADINGS = {
    "job summary",
    "job description",
    "about the role",
    "about us",
    "overview",
    "summary",
    "role",
}


def _session_title(s: ScreeningSession) -> str:
    """Title the user typed, else the role named in the JD, else its first meaningful line."""
    if s.title and s.title.strip():
        return s.title.strip()
    # ponytail: regex heuristic; misses unusual phrasing, which is why the form has a title field
    match = _ROLE_PATTERN.search(s.job_description)
    if match:
        return match.group(1).strip()
    lines = [ln.strip() for ln in s.job_description.splitlines() if ln.strip()]
    first = next((ln for ln in lines if ln.lower().rstrip(":") not in _GENERIC_HEADINGS), "Untitled role")
    return first[:80]


@router.get("/sessions", response_model=list)
async def list_sessions(db: Session = Depends(get_session)):
    sessions = db.exec(select(ScreeningSession).order_by(ScreeningSession.created_at.desc())).all()
    shortlisted = dict(
        db.exec(
            select(Candidate.session_id, func.count())
            .where(Candidate.decision == "shortlist")
            .group_by(Candidate.session_id)
        ).all()
    )
    return [
        {
            "id": s.id,
            "title": _session_title(s),
            "created_at": s.created_at,
            "status": s.status,
            "total_resumes": s.total_resumes,
            "qualified_count": s.qualified_count,
            "shortlisted_count": shortlisted.get(s.id, 0),
        }
        for s in sessions
    ]


@router.get("/{session_id}", response_model=dict)
async def get_screening_session(session_id: str, db: Session = Depends(get_session)):
    session = db.get(ScreeningSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return {
        "id": session.id,
        "title": _session_title(session),
        "status": session.status,
        "blind_mode": bool(session.blind_mode),
        "criteria_human_readable": session.criteria_human_readable,
        "criteria_json": json.loads(session.criteria_json) if session.criteria_json else None,
    }


@router.delete("/{session_id}", response_model=dict)
async def delete_screening_session(session_id: str, db: Session = Depends(get_session)):
    session = db.get(ScreeningSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    for model in (Candidate, CriteriaConversation):
        for row in db.exec(select(model).where(model.session_id == session_id)).all():
            db.delete(row)
    db.delete(session)
    db.commit()
    # Uploaded resumes are personal data: remove them with the session
    shutil.rmtree(os.path.join(settings.UPLOAD_DIR, session_id), ignore_errors=True)
    return {"deleted": session_id}


@router.post("/start", response_model=SessionResponse)
async def start_screening(request: SessionCreate, session: Session = Depends(get_session)):
    # Create session
    db_session = ScreeningSession(
        title=request.title,
        job_description=request.job_description,
        keep_count=request.keep_count,
        hr_notes=request.hr_notes,
        blind_mode=request.blind_mode,
    )

    # Generate initial criteria
    try:
        criteria_output, usage = await generate_criteria(request.job_description, request.hr_notes or "")

        # Validate that we got the expected fields
        human_readable = criteria_output.get("human_readable")
        structured = criteria_output.get("structured")

        if not human_readable:
            logger.error("LLM response missing 'human_readable'. Got keys: %s", list(criteria_output.keys()))
            raise ValueError("LLM did not return human_readable criteria")

        db_session.criteria_human_readable = human_readable
        db_session.criteria_json = json.dumps(structured) if structured else "{}"
        db_session.status = "draft"
        # Track token usage
        db_session.total_input_tokens = usage.get("input_tokens", 0)
        db_session.total_output_tokens = usage.get("output_tokens", 0)
    except Exception as e:
        logger.exception("Failed to generate criteria")
        raise HTTPException(status_code=500, detail=f"Criteria generation failed: {e!s}") from e

    session.add(db_session)
    session.commit()
    session.refresh(db_session)

    # Manually construct response to parse JSON string
    return SessionResponse(
        id=str(db_session.id),
        status=db_session.status,
        created_at=db_session.created_at,
        criteria_human_readable=db_session.criteria_human_readable,
        criteria_json=json.loads(db_session.criteria_json) if db_session.criteria_json else None,
        total_resumes=db_session.total_resumes,
        processed_count=db_session.processed_count,
        qualified_count=db_session.qualified_count,
    )


@router.post("/{session_id}/upload")
async def upload_resumes(
    session_id: str, files: list[UploadFile] = File(...), db: Session = Depends(get_session)
):
    session = db.get(ScreeningSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    upload_dir = os.path.join(settings.UPLOAD_DIR, str(session.id))
    os.makedirs(upload_dir, exist_ok=True)
    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024

    uploaded_count = 0
    failed_files = []
    warnings = []
    # fingerprint -> id of the first candidate seen with it (earlier uploads + this request)
    seen_hashes = {}
    for h, cid in db.exec(
        select(Candidate.text_hash, Candidate.id)
        .where(Candidate.session_id == session_id, Candidate.text_hash.is_not(None))
        .order_by(Candidate.parsed_at)
    ).all():
        seen_hashes.setdefault(h, cid)

    for file in files:
        # Strip any directory parts so "../../x" can't escape the upload dir
        filename = os.path.basename(file.filename or "")
        try:
            ext = os.path.splitext(filename)[1].lower()
            if ext not in (".pdf", ".docx"):
                raise ValueError("Only PDF and Word (.docx) files are accepted")
            content = file.file.read(max_bytes + 1)
            if len(content) > max_bytes:
                raise ValueError(f"File exceeds {settings.MAX_UPLOAD_MB} MB")
            if ext == ".pdf" and not content.startswith(b"%PDF"):
                raise ValueError("Not a valid PDF")
            if ext == ".docx" and not content.startswith(b"PK"):
                raise ValueError("Not a valid Word document")

            text, warning = (
                extract_text_from_pdf(content) if ext == ".pdf" else extract_text_from_docx(content)
            )
            text_hash = text_fingerprint(text)
            candidate = Candidate(
                session_id=session_id,
                filename=filename,
                original_text=text,
                text_hash=text_hash,
                duplicate_of=seen_hashes.get(text_hash) if text_hash else None,
                extraction_warning=warning,
                parsed_at=datetime.now(UTC),
            )
            candidate.stored_filename = f"{candidate.id}{ext}"
            with open(os.path.join(upload_dir, candidate.stored_filename), "wb") as buffer:
                buffer.write(content)
            if text_hash:
                seen_hashes.setdefault(text_hash, candidate.id)
            if warning:
                warnings.append({"filename": filename, "warning": warning})

            db.add(candidate)
            uploaded_count += 1
        except Exception as e:
            failed_files.append({"filename": filename or file.filename, "error": str(e)})

    session.total_resumes += uploaded_count
    db.add(session)
    db.commit()

    return {"uploaded_count": uploaded_count, "failed_files": failed_files, "warnings": warnings}


@router.post("/{session_id}/import-past")
async def import_past_applicants(session_id: str, db: Session = Depends(get_session)):
    """Copy applicants (text + file) from other sessions into this one, skipping duplicate text."""
    session = db.get(ScreeningSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    target_dir = os.path.join(settings.UPLOAD_DIR, session_id)
    seen = set(
        db.exec(
            select(Candidate.text_hash).where(
                Candidate.session_id == session_id, Candidate.text_hash.is_not(None)
            )
        ).all()
    )
    sources = db.exec(
        select(Candidate)
        .where(Candidate.session_id != session_id, Candidate.original_text.is_not(None))
        .order_by(Candidate.parsed_at)
    ).all()

    imported = skipped = 0
    for src in sources:
        if not (src.original_text or "").strip():
            continue
        text_hash = text_fingerprint(src.original_text)  # legacy rows have no stored hash
        if not text_hash:
            continue
        if text_hash in seen:
            skipped += 1
            continue
        seen.add(text_hash)

        new = Candidate(
            session_id=session_id,
            filename=src.filename,
            original_text=src.original_text,
            extraction_warning=src.extraction_warning,
            text_hash=text_hash,
            imported_from_session=src.session_id,
            parsed_at=datetime.now(UTC),
        )
        src_path = os.path.join(settings.UPLOAD_DIR, src.session_id, src.stored_filename or src.filename)
        if os.path.isfile(src_path):
            ext = os.path.splitext(src.filename)[1].lower()
            os.makedirs(target_dir, exist_ok=True)
            try:
                shutil.copyfile(src_path, os.path.join(target_dir, f"{new.id}{ext}"))
                new.stored_filename = f"{new.id}{ext}"
            except OSError:
                logger.warning("Could not copy resume file for imported candidate %s", new.id)
        clear_scoring_failed(new)  # a source's failed score says nothing about this session
        db.add(new)
        imported += 1

    session.total_resumes += imported
    db.add(session)
    db.commit()
    return {"imported": imported, "skipped_duplicates": skipped}


@router.post("/{session_id}/criteria/refine", response_model=CriteriaRefinementResponse)
async def refine_session_criteria(
    session_id: str, request: CriteriaRefinementRequest, db: Session = Depends(get_session)
):
    session = db.get(ScreeningSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    current_json = json.loads(session.criteria_json) if session.criteria_json else {}

    # Fetch conversation history
    history_records = db.exec(
        select(CriteriaConversation)
        .where(CriteriaConversation.session_id == session_id)
        .order_by(CriteriaConversation.created_at.asc())
    ).all()

    conversation_history = [{"role": h.role, "message": h.message} for h in history_records]

    # Generate refinement
    try:
        new_criteria, usage = await refine_criteria(
            current_human=session.criteria_human_readable,
            current_json=current_json,
            feedback=request.feedback or request.paste_criteria,
            conversation_history=conversation_history,
        )

        # update session
        session.criteria_human_readable = new_criteria.get("human_readable")
        session.criteria_json = json.dumps(new_criteria.get("structured"))
        session.criteria_version += 1
        # Accumulate token usage
        session.total_input_tokens = (session.total_input_tokens or 0) + usage.get("input_tokens", 0)
        session.total_output_tokens = (session.total_output_tokens or 0) + usage.get("output_tokens", 0)

        # If criteria changed after processing, mark as needing re-process
        if session.status == "completed":
            session.status = "criteria_updated"

        # Log conversation
        conv = CriteriaConversation(
            session_id=session_id, role="user", message=request.feedback or "Paste criteria"
        )
        db.add(conv)
        db.add(session)
        db.commit()

        return {
            "criteria_human_readable": session.criteria_human_readable,
            "criteria_json": new_criteria.get("structured"),
            "changes_made": new_criteria.get("changes_made"),
            "needs_reprocess": session.status == "criteria_updated",
        }
    except Exception as e:
        logger.exception("Criteria refinement failed")
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.post("/{session_id}/process")
async def process_resumes(
    session_id: str, background_tasks: BackgroundTasks, db: Session = Depends(get_session)
):
    session = db.get(ScreeningSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # Check if this is a re-process (criteria updated after completion)
    is_reprocess = session.status == "criteria_updated"

    if is_reprocess:
        # Reset candidate scores for re-processing
        candidates = db.query(Candidate).filter(Candidate.session_id == session_id).all()
        for c in candidates:
            c.passed_dealbreakers = None
            c.rejection_reason = None
            c.final_score = None
            c.one_liner = None
            c.category_scores_json = None
            c.strengths_json = None
            c.concerns_json = None
            c.highlights_json = None
            c.processed_at = None
            c.interview_questions_json = None
            c.scored_model = None
            c.scored_criteria_version = None
            clear_scoring_failed(c)
            db.add(c)
        # Reset session counters but keep token usage (cumulative)
        session.processed_count = 0
        session.qualified_count = 0
        session.insights_json = None

    session.status = "processing"
    session.criteria_locked_at = datetime.now(UTC)
    db.add(session)
    db.commit()

    background_tasks.add_task(process_session_background, session_id)

    return {"status": "processing_started", "is_reprocess": is_reprocess}


@router.get("/{session_id}/results", response_model=dict)  # Using dict for flexibility with insights
async def get_results(session_id: str, db: Session = Depends(get_session)):
    session = db.get(ScreeningSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # Get candidates ranked
    # Ranking logic: Passed dealbreakers first, then score
    candidates = db.exec(
        select(Candidate)
        .where(Candidate.session_id == session_id)
        .order_by(Candidate.passed_dealbreakers.desc(), Candidate.final_score.desc())
    ).all()

    # Simple transform to response schema - include ALL candidates
    candidate_list = []
    skipped_count = 0
    for c in candidates:
        if c.processed_at is not None:  # Processed candidates
            candidate_list.append(
                {
                    "id": c.id,
                    "filename": c.filename,
                    "final_score": c.final_score or 0,
                    "passed_dealbreakers": c.passed_dealbreakers,
                    "one_liner": c.one_liner,
                    "rejection_reason": c.rejection_reason,
                    "extraction_warning": c.extraction_warning,
                    "decision": c.decision,
                    "notes": c.notes,
                    "duplicate_of": c.duplicate_of,
                    "imported_from_session": c.imported_from_session,
                }
            )
        elif c.extraction_warning:  # Failed to extract - show in results with warning
            skipped_count += 1
            candidate_list.append(
                {
                    "id": c.id,
                    "filename": c.filename,
                    "final_score": None,
                    "passed_dealbreakers": None,
                    "one_liner": None,
                    "rejection_reason": None,
                    "extraction_warning": c.extraction_warning,
                    "skipped": True,
                    "duplicate_of": c.duplicate_of,
                    "imported_from_session": c.imported_from_session,
                }
            )

    pricing = None
    if settings.LLM_PRICE_INPUT_PER_MTOK is not None and settings.LLM_PRICE_OUTPUT_PER_MTOK is not None:
        pricing = {
            "input": settings.LLM_PRICE_INPUT_PER_MTOK,
            "output": settings.LLM_PRICE_OUTPUT_PER_MTOK,
            "cache_write": settings.LLM_PRICE_CACHE_WRITE_PER_MTOK,
            "cache_read": settings.LLM_PRICE_CACHE_READ_PER_MTOK,
        }

    return {
        "session": {
            "id": session.id,
            "title": _session_title(session),
            "total_resumes": session.total_resumes,
            "processed_count": session.processed_count,
            "qualified_count": session.qualified_count,
            "skipped_count": skipped_count,
            "status": session.status,
            "blind_mode": bool(session.blind_mode),
            "total_input_tokens": session.total_input_tokens or 0,
            "total_output_tokens": session.total_output_tokens or 0,
            "total_cache_creation_tokens": session.total_cache_creation_tokens or 0,
            "total_cache_read_tokens": session.total_cache_read_tokens or 0,
            "pricing": pricing,
        },
        "candidates": candidate_list,
        "insights": json.loads(session.insights_json) if session.insights_json else {},
    }


@router.get("/{session_id}/candidate/{candidate_id}", response_model=CandidateDetailResponse)
async def get_candidate_detail(session_id: str, candidate_id: str, db: Session = Depends(get_session)):
    candidate = db.get(Candidate, candidate_id)
    if not candidate or candidate.session_id != session_id:
        raise HTTPException(status_code=404, detail="Candidate not found")

    category_scores = json.loads(candidate.category_scores_json) if candidate.category_scores_json else None
    session = db.get(ScreeningSession, session_id)
    seen_text = (
        redact_pii(candidate.original_text) if session and session.blind_mode else candidate.original_text
    )
    return CandidateDetailResponse(
        id=candidate.id,
        filename=candidate.filename,
        final_score=candidate.final_score,
        passed_dealbreakers=candidate.passed_dealbreakers,
        one_liner=candidate.one_liner,
        rejection_reason=candidate.rejection_reason,
        category_scores=category_scores,
        strengths=json.loads(candidate.strengths_json) if candidate.strengths_json else None,
        concerns=json.loads(candidate.concerns_json) if candidate.concerns_json else None,
        highlights=json.loads(candidate.highlights_json) if candidate.highlights_json else None,
        original_text=candidate.original_text,
        decision=candidate.decision,
        notes=candidate.notes,
        unverified_evidence=unverified_quotes(seen_text, category_scores),
        interview_questions=json.loads(candidate.interview_questions_json)
        if candidate.interview_questions_json
        else None,
        scored_model=candidate.scored_model,
        scored_criteria_version=candidate.scored_criteria_version,
    )


@router.post("/{session_id}/candidate/{candidate_id}/interview-questions", response_model=dict)
async def suggest_interview_questions(session_id: str, candidate_id: str, db: Session = Depends(get_session)):
    candidate = db.get(Candidate, candidate_id)
    if not candidate or candidate.session_id != session_id:
        raise HTTPException(status_code=404, detail="Candidate not found")
    if candidate.processed_at is None:
        raise HTTPException(status_code=409, detail="Candidate has not been scored yet")
    session = db.get(ScreeningSession, session_id)

    category_scores = json.loads(candidate.category_scores_json) if candidate.category_scores_json else None
    resume_text = redact_pii(candidate.original_text) if session.blind_mode else candidate.original_text
    try:
        questions, usage = await generate_interview_questions(
            criteria=json.loads(session.criteria_json) if session.criteria_json else {},
            concerns=json.loads(candidate.concerns_json) if candidate.concerns_json else [],
            category_scores=category_scores,
            claims=unverified_quotes(resume_text, category_scores),
            resume_text=resume_text,
        )
    except Exception:
        logger.exception("Interview question generation failed")
        raise HTTPException(
            status_code=502, detail="The AI did not return usable questions. Try again."
        ) from None

    session.total_input_tokens = (session.total_input_tokens or 0) + usage.get("input_tokens", 0)
    session.total_output_tokens = (session.total_output_tokens or 0) + usage.get("output_tokens", 0)
    session.total_cache_creation_tokens = (session.total_cache_creation_tokens or 0) + usage.get(
        "cache_creation_input_tokens", 0
    )
    session.total_cache_read_tokens = (session.total_cache_read_tokens or 0) + usage.get(
        "cache_read_input_tokens", 0
    )
    if not questions:
        db.add(session)
        db.commit()
        raise HTTPException(status_code=502, detail="The AI did not return usable questions. Try again.")
    candidate.interview_questions_json = json.dumps(questions)
    db.add(candidate)
    db.add(session)
    db.commit()
    return {"questions": questions}


@router.patch("/{session_id}/candidate/{candidate_id}", response_model=dict)
async def update_candidate_review(
    session_id: str, candidate_id: str, request: CandidateReviewUpdate, db: Session = Depends(get_session)
):
    candidate = db.get(Candidate, candidate_id)
    if not candidate or candidate.session_id != session_id:
        raise HTTPException(status_code=404, detail="Candidate not found")
    # Only fields the client actually sent change; decision=null clears it
    for field, value in request.model_dump(exclude_unset=True).items():
        setattr(candidate, field, value)
    db.add(candidate)
    db.commit()
    return {"id": candidate.id, "decision": candidate.decision, "notes": candidate.notes}
