from sqlalchemy import func
from sqlmodel import Session, col, select

from app.db.tables import Candidate
from app.domain.errors import NotFound
from app.domain.warnings import without_scoring_failed


class CandidateRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_in_session(self, session_id: str, candidate_id: str) -> Candidate:
        c = self.db.get(Candidate, candidate_id)
        if c is None or c.session_id != session_id:
            raise NotFound("Candidate not found")
        return c

    def list_for_session(self, session_id: str) -> list[Candidate]:
        return list(
            self.db.exec(
                select(Candidate)
                .where(Candidate.session_id == session_id)
                .order_by(col(Candidate.parsed_at), col(Candidate.id))
            ).all()
        )

    def list_ranked(self, session_id: str) -> list[Candidate]:
        """The one ranking for results and CSV: passed dealbreakers first, then score, NULLs last."""
        return list(
            self.db.exec(
                select(Candidate)
                .where(Candidate.session_id == session_id)
                .order_by(
                    col(Candidate.passed_dealbreakers).desc().nulls_last(),
                    col(Candidate.final_score).desc().nulls_last(),
                    col(Candidate.parsed_at),
                    col(Candidate.id),
                )
            ).all()
        )

    def text_hashes(self, session_id: str) -> dict[str, str]:
        """text hash -> id of the first candidate (by parsed_at) with that text."""
        rows = self.db.exec(
            select(Candidate.text_hash, Candidate.id)
            .where(Candidate.session_id == session_id, col(Candidate.text_hash).is_not(None))
            .order_by(col(Candidate.parsed_at), col(Candidate.id))
        ).all()
        out: dict[str, str] = {}
        for text_hash, cid in rows:
            if text_hash is not None:
                out.setdefault(text_hash, cid)
        return out

    def importable(self, excluding_session_id: str) -> list[Candidate]:
        return list(
            self.db.exec(
                select(Candidate)
                .where(
                    Candidate.session_id != excluding_session_id,
                    col(Candidate.original_text).is_not(None),
                )
                .order_by(col(Candidate.parsed_at), col(Candidate.id))
            ).all()
        )

    def reset_scores(self, session_id: str) -> None:
        for c in self.list_for_session(session_id):
            c.passed_dealbreakers = None
            c.rejection_reason = None
            c.final_score = None
            c.one_liner = None
            c.category_scores = None
            c.strengths = None
            c.concerns = None
            c.highlights = None
            c.processed_at = None
            c.interview_questions = None
            c.scored_model = None
            c.scored_criteria_version = None
            c.extraction_warning = without_scoring_failed(c.extraction_warning)
            self.db.add(c)

    def count(self, session_id: str) -> int:
        n = self.db.exec(
            select(func.count()).select_from(Candidate).where(Candidate.session_id == session_id)
        ).one()
        return int(n)
