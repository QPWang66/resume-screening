"""Shapes only the HTTP API uses. The bodies the use cases take and return live in
app/services/schemas.py. The frontend reads these field names: keep them stable."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, model_validator

from app.domain.models import InterviewQuestion


# --- Sessions ---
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


class SessionDeleted(BaseModel):
    deleted: str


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
