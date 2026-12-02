"""Stored values stay the lowercase strings already in the database."""

from enum import StrEnum


class SessionStatus(StrEnum):
    DRAFT = "draft"
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    CRITERIA_UPDATED = "criteria_updated"
    FAILED = "failed"


class Decision(StrEnum):
    SHORTLIST = "shortlist"
    MAYBE = "maybe"
    REJECT = "reject"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
