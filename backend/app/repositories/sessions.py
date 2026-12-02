from sqlalchemy import delete, func
from sqlmodel import Session, col, select

from app.db.tables import Candidate, CriteriaConversation, Job, ScreeningSession
from app.domain.enums import Decision
from app.domain.errors import NotFound
from app.domain.state import BUSY


class SessionRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, id: str) -> ScreeningSession:
        s = self.db.get(ScreeningSession, id)
        if s is None:
            raise NotFound("Session not found")
        return s

    def list_with_shortlist_counts(self) -> list[tuple[ScreeningSession, int]]:
        """Newest first, each with the number of candidates decided as shortlist."""
        sessions = self.db.exec(
            select(ScreeningSession).order_by(col(ScreeningSession.created_at).desc())
        ).all()
        counts = dict(
            self.db.exec(
                select(Candidate.session_id, func.count())
                .where(Candidate.decision == Decision.SHORTLIST)
                .group_by(col(Candidate.session_id))
            ).all()
        )
        return [(s, counts.get(s.id, 0)) for s in sessions]

    def busy(self) -> list[ScreeningSession]:
        """Sessions queued or being scored."""
        return list(
            self.db.exec(select(ScreeningSession).where(col(ScreeningSession.status).in_(BUSY))).all()
        )

    def add(self, s: ScreeningSession) -> None:
        self.db.add(s)

    def delete_cascade(self, id: str) -> None:
        """Delete the session and its candidates, conversation and jobs (rows only, not files)."""
        s = self.get(id)
        self.db.execute(delete(Candidate).where(col(Candidate.session_id) == id))
        self.db.execute(delete(CriteriaConversation).where(col(CriteriaConversation.session_id) == id))
        self.db.execute(delete(Job).where(col(Job.session_id) == id))
        self.db.delete(s)
        self.db.flush()

    def conversation(self, id: str) -> list[CriteriaConversation]:
        return list(
            self.db.exec(
                select(CriteriaConversation)
                .where(CriteriaConversation.session_id == id)
                .order_by(col(CriteriaConversation.id))
            ).all()
        )

    def add_turn(self, session_id: str, role: str, message: str) -> None:
        self.db.add(CriteriaConversation(session_id=session_id, role=role, message=message))
