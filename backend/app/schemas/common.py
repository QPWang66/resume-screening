from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


# --- Criteria ---
class CriteriaItem(BaseModel):
    text: str
    key: str | None = None


class CriteriaCategory(BaseModel):
    id: str
    display_name: str
    emoji: str
    weight: float | None = None
    is_dealbreaker: bool
    items: list[CriteriaItem]


class CriteriaSchema(BaseModel):
    version: int
    categories: list[CriteriaCategory]


# --- Session ---
class SessionCreate(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    job_description: str
    keep_count: int
    hr_notes: str | None = None
    blind_mode: bool = False


class SessionResponse(BaseModel):
    id: str
    status: str
    created_at: datetime
    # We might return criteria as object if parsed, but for now string is fine or we parse it
    criteria_human_readable: str | None = None
    criteria_json: dict[str, Any] | None = None  # Transformed from string in logic

    total_resumes: int
    processed_count: int
    qualified_count: int


class SessionUpdate(BaseModel):
    # For updating criteria via chat implicitly
    pass


class CriteriaRefinementRequest(BaseModel):
    feedback: str | None = None
    paste_criteria: str | None = None


class CriteriaRefinementResponse(BaseModel):
    criteria_human_readable: str
    criteria_json: dict[str, Any]
    changes_made: str | None = None


# --- Candidate ---


class CandidateResponse(BaseModel):
    id: str
    filename: str
    final_score: int | None = None
    passed_dealbreakers: bool | None = None
    one_liner: str | None = None
    # Add other fields as needed for list view


class CandidateDetailResponse(CandidateResponse):
    rejection_reason: str | None = None
    category_scores: dict[str, Any] | None = None  # Parsed from json
    strengths: list[str] | None = None
    concerns: list[str] | None = None
    highlights: list[str] | None = None
    original_text: str | None = None
    decision: str | None = None
    notes: str | None = None
    unverified_evidence: list[str] = []
    interview_questions: list[dict[str, str]] | None = None
    scored_model: str | None = None
    scored_criteria_version: int | None = None


class CandidateReviewUpdate(BaseModel):
    decision: Literal["shortlist", "maybe", "reject"] | None = None
    notes: str | None = Field(default=None, max_length=5000)
