"""Request and response bodies of the HTTP API. The frontend reads these field names: keep them stable."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.domain.enums import Decision
from app.domain.models import InterviewQuestion


# --- Sessions ---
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
    criteria_human_readable: str | None = None
    criteria_json: dict[str, Any] | None = None
    total_resumes: int
    processed_count: int
    qualified_count: int


# --- Criteria ---
class CriteriaRefinementRequest(BaseModel):
    feedback: str | None = None
    paste_criteria: str | None = None

    @model_validator(mode="after")
    def _one_given(self) -> "CriteriaRefinementRequest":
        if self.feedback is None and self.paste_criteria is None:
            raise ValueError("Send feedback or paste_criteria")
        return self


class CriteriaRefinementResponse(BaseModel):
    criteria_human_readable: str
    criteria_json: dict[str, Any]
    changes_made: str | None = None
    needs_reprocess: bool


# --- Resume intake ---
class FileError(BaseModel):
    filename: str
    error: str


class FileWarning(BaseModel):
    filename: str
    warning: str


class UploadReport(BaseModel):
    uploaded_count: int
    failed_files: list[FileError]
    warnings: list[FileWarning]


class ImportReport(BaseModel):
    imported: int
    skipped_duplicates: int


# --- Screening runs ---
class RunRequested(BaseModel):
    status: Literal["processing_started"] = "processing_started"
    is_reprocess: bool


# --- Review ---
class SessionSummary(BaseModel):
    id: str
    title: str
    created_at: datetime
    status: str
    total_resumes: int
    qualified_count: int
    shortlisted_count: int


class SessionDetail(BaseModel):
    id: str
    title: str
    status: str
    blind_mode: bool
    criteria_human_readable: str | None
    criteria_json: dict[str, Any] | None


class SessionDeleted(BaseModel):
    deleted: str


class Pricing(BaseModel):
    """USD per 1M tokens."""

    input: float
    output: float
    cache_write: float | None
    cache_read: float | None


class ResultsSession(BaseModel):
    id: str
    title: str
    total_resumes: int
    processed_count: int
    qualified_count: int
    skipped_count: int
    status: str
    blind_mode: bool
    total_input_tokens: int
    total_output_tokens: int
    total_cache_creation_tokens: int
    total_cache_read_tokens: int
    pricing: Pricing | None


class ScoredRow(BaseModel):
    id: str
    filename: str
    final_score: int
    passed_dealbreakers: bool | None
    one_liner: str | None
    rejection_reason: str | None
    extraction_warning: str | None
    decision: str | None
    notes: str | None
    duplicate_of: str | None
    imported_from_session: str | None


class SkippedRow(BaseModel):
    """A resume with no score because its text could not be extracted (or scoring failed)."""

    id: str
    filename: str
    final_score: None = None
    passed_dealbreakers: None = None
    one_liner: None = None
    rejection_reason: None = None
    extraction_warning: str | None
    skipped: Literal[True] = True
    duplicate_of: str | None
    imported_from_session: str | None


class ResultsView(BaseModel):
    session: ResultsSession
    candidates: list[ScoredRow | SkippedRow]
    insights: dict[str, Any]


class CandidateDetail(BaseModel):
    id: str
    filename: str
    final_score: int | None = None
    passed_dealbreakers: bool | None = None
    one_liner: str | None = None
    rejection_reason: str | None = None
    category_scores: dict[str, Any] | None = None
    strengths: list[str] | None = None
    concerns: list[str] | None = None
    highlights: list[str] | None = None
    original_text: str | None = None
    decision: str | None = None
    notes: str | None = None
    unverified_evidence: list[str] = Field(default_factory=list)
    interview_questions: list[dict[str, str]] | None = None
    scored_model: str | None = None
    scored_criteria_version: int | None = None


class ReviewUpdate(BaseModel):
    """Only the fields sent change; `decision: null` clears the decision."""

    decision: Decision | None = None
    notes: str | None = Field(default=None, max_length=5000)


class ReviewState(BaseModel):
    id: str
    decision: str | None
    notes: str | None


# --- Interview ---
class InterviewQuestionsResponse(BaseModel):
    questions: list[InterviewQuestion]


# --- Settings and health ---
class LLMPublicConfig(BaseModel):
    """The saved LLM settings as the Settings dialog sees them: the key only as "***" when set."""

    provider: Literal["openai", "anthropic"]
    model: str
    base_url: str | None
    api_key: Literal["***"] | None


class Health(BaseModel):
    status: Literal["ok"] = "ok"
