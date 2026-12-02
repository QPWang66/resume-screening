"""Draft a session's screening criteria from the job description, then refine them in conversation."""

import logging

from sqlmodel import Session

from app.db.tables import ScreeningSession
from app.domain.enums import SessionStatus
from app.domain.errors import Conflict, DomainError, LLMBadOutput, LLMUnavailable
from app.domain.state import ensure_idle, transition
from app.llm import tasks
from app.llm.registry import LLMRegistry
from app.repositories.sessions import SessionRepository
from app.services.schemas import SessionCreate

logger = logging.getLogger(__name__)

PASTED_TURN = "Paste criteria"
DRAFT_FAILED = "Criteria generation failed"


class CriteriaService:
    def __init__(self, db: Session, llm: LLMRegistry) -> None:
        self.db = db
        self.llm = llm
        self.sessions = SessionRepository(db)

    async def start(self, req: SessionCreate) -> ScreeningSession:
        """Create a session with drafted criteria. Nothing is stored if drafting fails; the error
        then says so ("Criteria generation failed: ...")."""
        try:
            draft, usage = await tasks.draft_criteria(
                self.llm.provider, req.job_description, req.hr_notes or ""
            )
        except (LLMUnavailable, LLMBadOutput) as e:
            logger.error("Failed to generate criteria: %s", type(e).__name__)
            raise type(e)(f"{DRAFT_FAILED}: {e.message}") from None
        s = ScreeningSession(
            title=req.title,
            job_description=req.job_description,
            keep_count=req.keep_count,
            hr_notes=req.hr_notes,
            blind_mode=req.blind_mode,
            criteria_human_readable=draft.human_readable,
            criteria=draft.structured,
            status=SessionStatus.DRAFT,
        )
        s.add_usage(usage)
        self.sessions.add(s)
        self.db.commit()
        self.db.refresh(s)
        return s

    async def refine(
        self, session_id: str, feedback: str, *, pasted: bool = False
    ) -> tuple[ScreeningSession, str | None]:
        """Apply the reviewer's feedback (or a pasted criteria list, `pasted=True`) to the criteria.
        Returns the session and the model's summary of what changed."""
        s = self.sessions.get(session_id)
        ensure_idle(s.status, "refine criteria")
        history = [(t.role, t.message) for t in self.sessions.conversation(session_id)]
        try:
            refined, usage = await tasks.refine_criteria(
                self.llm.provider,
                current_human=s.criteria_human_readable or "",
                current_json=s.criteria or {},
                request=feedback,
                history=history,
            )
        except DomainError as e:
            logger.error("Criteria refinement failed: %s", type(e).__name__)
            raise

        # The call took seconds: re-read the session. If a run started meanwhile, record the
        # tokens spent but leave the criteria the run locked.
        self.db.refresh(s)
        s.add_usage(usage)
        try:
            ensure_idle(s.status, "refine criteria")
        except Conflict:
            self.db.commit()
            raise
        s.criteria_human_readable = refined.human_readable
        s.criteria = refined.structured
        s.criteria_version += 1
        # Criteria changed after scoring: the scores are stale until the session is re-run
        if s.status == SessionStatus.COMPLETED:
            s.status = transition(s.status, SessionStatus.CRITERIA_UPDATED)
        self.sessions.add_turn(session_id, "user", PASTED_TURN if pasted else feedback)
        self.sessions.add(s)
        self.db.commit()
        return s, refined.changes_made
