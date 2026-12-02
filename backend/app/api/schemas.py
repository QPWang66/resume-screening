"""Request and response bodies of the HTTP API. The frontend reads these field names: keep them stable."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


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
