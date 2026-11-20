from sqlmodel import SQLModel, Field, Relationship
from typing import Optional, Any
from datetime import datetime
import uuid

class CandidateBase(SQLModel):
    filename: str
    original_text: Optional[str] = None
    extraction_warning: Optional[str] = None  # Warning from PDF extraction (OCR used, failed, etc.)

    # Evaluation
    passed_dealbreakers: Optional[bool] = None
    rejection_reason: Optional[str] = None
    final_score: Optional[int] = None
    one_liner: Optional[str] = None

    # Stored as JSON strings
    category_scores_json: Optional[str] = None
    strengths_json: Optional[str] = None
    concerns_json: Optional[str] = None
    highlights_json: Optional[str] = None
    interview_questions_json: Optional[str] = None

    # Reviewer workflow
    decision: Optional[str] = None  # shortlist, maybe, reject
    notes: Optional[str] = None

class Candidate(CandidateBase, table=True):
    __tablename__ = "candidates"
    
    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    session_id: str = Field(foreign_key="screening_sessions.id")
    parsed_at: Optional[datetime] = None
    processed_at: Optional[datetime] = None
    scored_model: Optional[str] = None  # "provider:model" that produced the score
    scored_criteria_version: Optional[int] = None
    stored_filename: Optional[str] = None  # name on disk (candidate id + ext); None on legacy rows
    text_hash: Optional[str] = None
    imported_from_session: Optional[str] = None  # source session when pulled in from a past screening
    duplicate_of: Optional[str] = None  # id of an earlier candidate in the session with the same text
    
    session: "ScreeningSession" = Relationship(back_populates="candidates")
