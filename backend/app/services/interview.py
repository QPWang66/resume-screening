"""Interview questions that probe a scored candidate's gaps and unverified claims."""

import logging

from sqlmodel import Session

from app.domain.errors import Conflict, DomainError, LLMBadOutput
from app.domain.evidence import unverified_quotes
from app.domain.models import InterviewQuestion
from app.domain.redact import redact_pii
from app.llm import tasks
from app.llm.registry import LLMRegistry
from app.repositories.candidates import CandidateRepository
from app.repositories.sessions import SessionRepository

logger = logging.getLogger(__name__)

NOT_SCORED = "Candidate has not been scored yet"
UNUSABLE = "The AI did not return usable questions. Try again."


class InterviewService:
    def __init__(self, db: Session, llm: LLMRegistry) -> None:
        self.db = db
        self.llm = llm
        self.sessions = SessionRepository(db)
        self.candidates = CandidateRepository(db)

    async def suggest(self, sid: str, cid: str) -> list[InterviewQuestion]:
        """Generate, store and return up to 5 questions. Token usage is recorded even when the
        reply held no usable question."""
        c = self.candidates.get_in_session(sid, cid)
        if c.processed_at is None:
            raise Conflict(NOT_SCORED)
        s = self.sessions.get(sid)

        # Blind mode: the model sees the same redacted text the scorer saw
        resume_text = redact_pii(c.original_text or "") if s.blind_mode else (c.original_text or "")
        try:
            questions, usage = await tasks.suggest_interview_questions(
                self.llm.provider,
                criteria=s.criteria or {},
                concerns=c.concerns or [],
                category_scores=c.category_scores,
                claims=unverified_quotes(resume_text, c.category_scores),
                resume_text=resume_text,
            )
        except DomainError as e:
            # The type only: an expected error needs no traceback, and the message is ours anyway
            logger.error("Interview question generation failed: %s", type(e).__name__)
            if isinstance(e, LLMBadOutput):
                raise LLMBadOutput(UNUSABLE) from None
            raise

        # The call took seconds; a scoring run may have added tokens meanwhile. Add to the
        # current totals, not the ones read before the call.
        self.db.refresh(s)
        s.add_usage(usage)
        self.sessions.add(s)
        if not questions:
            self.db.commit()
            raise LLMBadOutput(UNUSABLE)
        c.interview_questions = [q.model_dump() for q in questions]
        self.db.add(c)
        self.db.commit()
        return questions
