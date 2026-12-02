"""ORM tables. Column names are what existing databases already have; only some Python attribute
names differ: the `*_json` columns are typed JSON attributes without the suffix (`criteria` is
stored in `criteria_json`). Status and decision columns are plain strings holding the enums'
lowercase values; SQLAlchemy's Enum type would store the member names instead."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, Column, Index, text
from sqlmodel import AutoString, Field, Relationship, SQLModel

from app.domain.enums import Decision, JobStatus, SessionStatus
from app.domain.usage import TokenUsage


def _new_id() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(UTC)


def _json(column_name: str) -> Any:
    # none_as_null: Python None is stored as SQL NULL, not the JSON text 'null'
    return Field(default=None, sa_column=Column(column_name, JSON(none_as_null=True)))


class ScreeningSession(SQLModel, table=True):
    __tablename__ = "screening_sessions"

    id: str = Field(default_factory=_new_id, primary_key=True)
    title: str | None = None
    job_description: str
    keep_count: int
    hr_notes: str | None = None

    # Criteria
    criteria_human_readable: str | None = None
    criteria: dict[str, Any] | None = _json("criteria_json")
    criteria_version: int = 1

    # Stats (denormalized)
    total_resumes: int = 0
    processed_count: int = 0
    qualified_count: int = 0

    # Token usage, cumulative over every LLM call for the session
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cache_creation_tokens: int = 0
    total_cache_read_tokens: int = 0

    status: SessionStatus = Field(default=SessionStatus.DRAFT, sa_type=AutoString)
    insights: dict[str, Any] | None = _json("insights_json")
    blind_mode: bool = False

    created_at: datetime = Field(default_factory=_now)
    criteria_locked_at: datetime | None = None

    candidates: list["Candidate"] = Relationship(back_populates="session")
    conversations: list["CriteriaConversation"] = Relationship(back_populates="session")

    @property
    def usage(self) -> TokenUsage:
        # `or 0`: columns added to old databases by the top-up hold NULL in old rows
        return TokenUsage(
            self.total_input_tokens or 0,
            self.total_output_tokens or 0,
            self.total_cache_creation_tokens or 0,
            self.total_cache_read_tokens or 0,
        )

    def add_usage(self, u: TokenUsage) -> None:
        total = self.usage + u
        self.total_input_tokens = total.input_tokens
        self.total_output_tokens = total.output_tokens
        self.total_cache_creation_tokens = total.cache_creation_input_tokens
        self.total_cache_read_tokens = total.cache_read_input_tokens


class CriteriaConversation(SQLModel, table=True):
    __tablename__ = "criteria_conversations"

    id: int | None = Field(default=None, primary_key=True)
    session_id: str = Field(foreign_key="screening_sessions.id")
    role: str  # user or assistant
    message: str
    created_at: datetime = Field(default_factory=_now)

    session: ScreeningSession = Relationship(back_populates="conversations")


class Candidate(SQLModel, table=True):
    __tablename__ = "candidates"

    id: str = Field(default_factory=_new_id, primary_key=True)
    session_id: str = Field(foreign_key="screening_sessions.id")
    filename: str
    original_text: str | None = None
    extraction_warning: str | None = None  # PDF extraction (OCR used, failed, ...) or scoring failure
    parsed_at: datetime | None = None

    # Evaluation
    passed_dealbreakers: bool | None = None
    rejection_reason: str | None = None
    final_score: int | None = None
    one_liner: str | None = None
    category_scores: dict[str, Any] | None = _json("category_scores_json")
    strengths: list[str] | None = _json("strengths_json")
    concerns: list[str] | None = _json("concerns_json")
    highlights: list[str] | None = _json("highlights_json")
    interview_questions: list[dict[str, Any]] | None = _json("interview_questions_json")
    processed_at: datetime | None = None
    scored_model: str | None = None  # "provider:model" that produced the score
    scored_criteria_version: int | None = None

    # Reviewer workflow
    decision: Decision | None = Field(default=None, sa_type=AutoString)
    notes: str | None = None

    stored_filename: str | None = None  # name on disk (candidate id + ext); None on legacy rows
    text_hash: str | None = None
    imported_from_session: str | None = None  # source session when pulled in from a past screening
    duplicate_of: str | None = None  # id of an earlier candidate in the session with the same text

    session: ScreeningSession = Relationship(back_populates="candidates")


class Job(SQLModel, table=True):
    """One requested scoring run for a session. Rows outlive the process, so a run interrupted by
    a restart is picked up again."""

    __tablename__ = "jobs"
    __table_args__ = (
        Index("ix_jobs_status_created_at", "status", "created_at"),
        # One run at a time per session, enforced by the database whatever the request timing
        Index(
            "uq_jobs_active_session",
            "session_id",
            unique=True,
            sqlite_where=text("status IN ('queued', 'running')"),
        ),
    )

    id: str = Field(default_factory=_new_id, primary_key=True)
    session_id: str = Field(foreign_key="screening_sessions.id")
    status: JobStatus = Field(default=JobStatus.QUEUED, sa_type=AutoString)
    resumed: bool = False  # re-queued after an interruption: keep scores already made
    attempts: int = 0
    error: str | None = None
    created_at: datetime = Field(default_factory=_now)
    started_at: datetime | None = None
    finished_at: datetime | None = None
