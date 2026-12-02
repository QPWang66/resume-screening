import uuid
from datetime import datetime

from sqlmodel import Field, Relationship, SQLModel


class CandidateBase(SQLModel):
    filename: str
    original_text: str | None = None
    extraction_warning: str | None = None  # Warning from PDF extraction (OCR used, failed, etc.)

    # Evaluation
    passed_dealbreakers: bool | None = None
    rejection_reason: str | None = None
    final_score: int | None = None
    one_liner: str | None = None

    # Stored as JSON strings
    category_scores_json: str | None = None
    strengths_json: str | None = None
    concerns_json: str | None = None
    highlights_json: str | None = None
    interview_questions_json: str | None = None

    # Reviewer workflow
    decision: str | None = None  # shortlist, maybe, reject
    notes: str | None = None


class Candidate(CandidateBase, table=True):
    __tablename__ = "candidates"

    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    session_id: str = Field(foreign_key="screening_sessions.id")
    parsed_at: datetime | None = None
    processed_at: datetime | None = None
    scored_model: str | None = None  # "provider:model" that produced the score
    scored_criteria_version: int | None = None
    stored_filename: str | None = None  # name on disk (candidate id + ext); None on legacy rows
    text_hash: str | None = None
    imported_from_session: str | None = None  # source session when pulled in from a past screening
    duplicate_of: str | None = None  # id of an earlier candidate in the session with the same text

    session: "ScreeningSession" = Relationship(back_populates="candidates")
