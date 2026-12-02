"""Reading sessions and results, and the reviewer's own input (decision, notes)."""

import shutil
from dataclasses import dataclass
from pathlib import Path

from sqlmodel import Session

from app.core.config import Settings
from app.domain.errors import NotFound
from app.domain.evidence import unverified_quotes
from app.domain.redact import redact_pii
from app.domain.state import ensure_idle
from app.domain.titles import session_title
from app.repositories.candidates import CandidateRepository
from app.repositories.sessions import SessionRepository
from app.services.export import results_csv
from app.services.report import render_shortlist_html
from app.services.schemas import (
    CandidateDetail,
    Pricing,
    ResultsSession,
    ResultsView,
    ReviewState,
    ReviewUpdate,
    ScoredRow,
    SessionDetail,
    SessionSummary,
    SkippedRow,
)

DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@dataclass(frozen=True)
class ResumeFile:
    """A candidate's original upload, as stored."""

    path: Path
    filename: str
    media_type: str


class ReviewService:
    def __init__(self, db: Session, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.sessions = SessionRepository(db)
        self.candidates = CandidateRepository(db)

    def list_sessions(self) -> list[SessionSummary]:
        return [
            SessionSummary(
                id=s.id,
                title=session_title(s.title, s.job_description),
                created_at=s.created_at,
                status=s.status,
                total_resumes=s.total_resumes,
                qualified_count=s.qualified_count,
                shortlisted_count=shortlisted,
            )
            for s, shortlisted in self.sessions.list_with_shortlist_counts()
        ]

    def get_session(self, id: str) -> SessionDetail:
        s = self.sessions.get(id)
        return SessionDetail(
            id=s.id,
            title=session_title(s.title, s.job_description),
            status=s.status,
            blind_mode=bool(s.blind_mode),
            criteria_human_readable=s.criteria_human_readable,
            criteria_json=s.criteria,
        )

    def delete_session(self, id: str, upload_dir: Path) -> None:
        """Delete the session's rows, then its uploaded resumes (personal data). Refused while
        screening runs: the worker would go on writing to the deleted rows."""
        ensure_idle(self.sessions.get(id).status, "delete this session")
        self.sessions.delete_cascade(id)
        self.db.commit()
        shutil.rmtree(upload_dir / id, ignore_errors=True)

    def results(self, id: str) -> ResultsView:
        s = self.sessions.get(id)
        rows: list[ScoredRow | SkippedRow] = []
        skipped = 0
        for c in self.candidates.list_ranked(id):
            if c.processed_at is not None:
                rows.append(
                    ScoredRow(
                        id=c.id,
                        filename=c.filename,
                        final_score=c.final_score or 0,
                        passed_dealbreakers=c.passed_dealbreakers,
                        one_liner=c.one_liner,
                        rejection_reason=c.rejection_reason,
                        extraction_warning=c.extraction_warning,
                        decision=c.decision,
                        notes=c.notes,
                        duplicate_of=c.duplicate_of,
                        imported_from_session=c.imported_from_session,
                    )
                )
            elif c.extraction_warning:  # no text, or scoring failed: listed with its warning
                skipped += 1
                rows.append(
                    SkippedRow(
                        id=c.id,
                        filename=c.filename,
                        extraction_warning=c.extraction_warning,
                        duplicate_of=c.duplicate_of,
                        imported_from_session=c.imported_from_session,
                    )
                )
            # else: waiting to be scored, not listed yet

        usage = s.usage
        return ResultsView(
            session=ResultsSession(
                id=s.id,
                title=session_title(s.title, s.job_description),
                total_resumes=s.total_resumes,
                processed_count=s.processed_count,
                qualified_count=s.qualified_count,
                skipped_count=skipped,
                status=s.status,
                blind_mode=bool(s.blind_mode),
                total_input_tokens=usage.input_tokens,
                total_output_tokens=usage.output_tokens,
                total_cache_creation_tokens=usage.cache_creation_input_tokens,
                total_cache_read_tokens=usage.cache_read_input_tokens,
                pricing=self._pricing(),
            ),
            candidates=rows,
            insights=s.insights or {},
        )

    def candidate_detail(self, sid: str, cid: str) -> CandidateDetail:
        c = self.candidates.get_in_session(sid, cid)
        s = self.sessions.get(sid)
        # Blind mode: the scorer saw redacted text, so its quotes are checked against that
        seen_text = redact_pii(c.original_text or "") if s.blind_mode else c.original_text
        return CandidateDetail(
            id=c.id,
            filename=c.filename,
            final_score=c.final_score,
            passed_dealbreakers=c.passed_dealbreakers,
            one_liner=c.one_liner,
            rejection_reason=c.rejection_reason,
            category_scores=c.category_scores,
            strengths=c.strengths,
            concerns=c.concerns,
            highlights=c.highlights,
            original_text=c.original_text,
            decision=c.decision,
            notes=c.notes,
            unverified_evidence=unverified_quotes(seen_text, c.category_scores),
            interview_questions=c.interview_questions,
            scored_model=c.scored_model,
            scored_criteria_version=c.scored_criteria_version,
        )

    def update_review(self, sid: str, cid: str, patch: ReviewUpdate) -> ReviewState:
        c = self.candidates.get_in_session(sid, cid)
        if "decision" in patch.model_fields_set:
            c.decision = patch.decision
        if "notes" in patch.model_fields_set:
            c.notes = patch.notes
        self.db.add(c)
        self.db.commit()
        return ReviewState(id=c.id, decision=c.decision, notes=c.notes)

    def export_csv(self, sid: str) -> str:
        """Results as CSV, ranked like the results screen."""
        self.sessions.get(sid)
        return results_csv(self.candidates.list_ranked(sid))

    def shortlist_report(self, sid: str) -> str:
        """One-page printable shortlist (HTML) for the hiring manager."""
        s = self.sessions.get(sid)
        return render_shortlist_html(s, self.candidates.list_for_session(sid))

    def resume_file(self, sid: str, cid: str, upload_dir: Path) -> ResumeFile:
        c = self.candidates.get_in_session(sid, cid)
        path = upload_dir / sid / (c.stored_filename or c.filename)
        if not path.exists():
            raise NotFound("Resume file not found")
        media_type = DOCX_MEDIA_TYPE if c.filename.lower().endswith(".docx") else "application/pdf"
        return ResumeFile(path, c.filename, media_type)

    def _pricing(self) -> Pricing | None:
        st = self.settings
        if st.LLM_PRICE_INPUT_PER_MTOK is None or st.LLM_PRICE_OUTPUT_PER_MTOK is None:
            return None
        return Pricing(
            input=st.LLM_PRICE_INPUT_PER_MTOK,
            output=st.LLM_PRICE_OUTPUT_PER_MTOK,
            cache_write=st.LLM_PRICE_CACHE_WRITE_PER_MTOK,
            cache_read=st.LLM_PRICE_CACHE_READ_PER_MTOK,
        )
