import uuid
from datetime import UTC, datetime

from sqlmodel import Field, Relationship, SQLModel


class ScreeningSessionBase(SQLModel):
    title: str | None = None
    job_description: str
    keep_count: int
    hr_notes: str | None = None

    # Criteria
    criteria_human_readable: str | None = None
    criteria_json: str | None = None  # Stored as JSON string
    criteria_version: int = 1

    # Stats (Denormalized)
    total_resumes: int = 0
    processed_count: int = 0
    qualified_count: int = 0

    # Token usage tracking
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cache_creation_tokens: int = 0
    total_cache_read_tokens: int = 0

    status: str = "draft"  # draft, criteria_locked, processing, completed
    insights_json: str | None = None
    blind_mode: bool = False


class ScreeningSession(ScreeningSessionBase, table=True):
    __tablename__ = "screening_sessions"

    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    criteria_locked_at: datetime | None = None

    candidates: list["Candidate"] = Relationship(back_populates="session")
    conversations: list["CriteriaConversation"] = Relationship(back_populates="session")


class CriteriaConversation(SQLModel, table=True):
    __tablename__ = "criteria_conversations"

    id: int | None = Field(default=None, primary_key=True)
    session_id: str = Field(foreign_key="screening_sessions.id")
    role: str  # user or assistant
    message: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    session: ScreeningSession = Relationship(back_populates="conversations")
