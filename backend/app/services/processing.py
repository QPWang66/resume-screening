"""Requesting a screening run. The run itself happens in the background."""

from datetime import UTC, datetime

from sqlmodel import Session

from app.api.schemas import RunRequested
from app.domain.enums import SessionStatus
from app.domain.errors import Conflict
from app.domain.state import ensure_idle, transition
from app.repositories.candidates import CandidateRepository
from app.repositories.jobs import JobRepository
from app.repositories.sessions import SessionRepository

NO_RESUMES = "Upload at least one resume first"


class ProcessingService:
    def __init__(self, db: Session, jobs: JobRepository) -> None:
        self.db = db
        self.jobs = jobs
        self.sessions = SessionRepository(db)
        self.candidates = CandidateRepository(db)

    def request_run(self, session_id: str) -> RunRequested:
        """Queue the session for scoring. The caller then starts (or wakes) whatever scores it."""
        s = self.sessions.get(session_id)
        ensure_idle(s.status, "start screening")
        if self.candidates.count(session_id) == 0:
            raise Conflict(NO_RESUMES)

        # Criteria changed since the last run: every score is stale. Decisions and notes stay;
        # token usage stays too (it is cumulative).
        is_reprocess = s.status == SessionStatus.CRITERIA_UPDATED
        if is_reprocess:
            self.candidates.reset_scores(session_id)
            s.processed_count = 0
            s.qualified_count = 0
            s.insights = None

        s.status = transition(s.status, SessionStatus.QUEUED)
        s.criteria_locked_at = datetime.now(UTC)
        self.sessions.add(s)
        try:
            # Another request got past ensure_idle at the same time; the database let only one in
            self.jobs.enqueue(session_id)
        except Conflict:
            self.db.rollback()
            raise
        self.db.commit()
        return RunRequested(is_reprocess=is_reprocess)
