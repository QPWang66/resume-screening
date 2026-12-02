"""Baseline: the three tables as the pre-migration app made them

Idempotent, so it also upgrades databases that predate Alembic: a missing table is created, a
table that exists only gets the baseline columns it lacks (older app versions topped tables up
column by column, so any subset may be there). The schema is frozen here on purpose; later model
changes get their own revisions.

Revision ID: 0001
Revises:
Create Date: 2026-12-01
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _str(name: str, nullable: bool = True) -> sa.Column[Any]:
    return sa.Column(name, sa.String(), nullable=nullable)


def _int(name: str, nullable: bool = True) -> sa.Column[Any]:
    return sa.Column(name, sa.Integer(), nullable=nullable)


def _tables() -> dict[str, list[sa.Column[Any] | sa.Constraint]]:
    """Fresh objects on every call: a Column can belong to only one table."""
    return {
        "screening_sessions": [
            _str("title"),
            _str("job_description", nullable=False),
            _int("keep_count", nullable=False),
            _str("hr_notes"),
            _str("criteria_human_readable"),
            _str("criteria_json"),
            _int("criteria_version", nullable=False),
            _int("total_resumes", nullable=False),
            _int("processed_count", nullable=False),
            _int("qualified_count", nullable=False),
            _int("total_input_tokens", nullable=False),
            _int("total_output_tokens", nullable=False),
            _int("total_cache_creation_tokens", nullable=False),
            _int("total_cache_read_tokens", nullable=False),
            _str("status", nullable=False),
            _str("insights_json"),
            sa.Column("blind_mode", sa.Boolean(), nullable=False),
            _str("id", nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("criteria_locked_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        ],
        "candidates": [
            _str("filename", nullable=False),
            _str("original_text"),
            _str("extraction_warning"),
            sa.Column("passed_dealbreakers", sa.Boolean(), nullable=True),
            _str("rejection_reason"),
            _int("final_score"),
            _str("one_liner"),
            _str("category_scores_json"),
            _str("strengths_json"),
            _str("concerns_json"),
            _str("highlights_json"),
            _str("interview_questions_json"),
            _str("decision"),
            _str("notes"),
            _str("id", nullable=False),
            _str("session_id", nullable=False),
            sa.Column("parsed_at", sa.DateTime(), nullable=True),
            sa.Column("processed_at", sa.DateTime(), nullable=True),
            _str("scored_model"),
            _int("scored_criteria_version"),
            _str("stored_filename"),
            _str("text_hash"),
            _str("imported_from_session"),
            _str("duplicate_of"),
            sa.PrimaryKeyConstraint("id"),
            sa.ForeignKeyConstraint(["session_id"], ["screening_sessions.id"]),
        ],
        "criteria_conversations": [
            sa.Column("id", sa.Integer(), nullable=False),
            _str("session_id", nullable=False),
            _str("role", nullable=False),
            _str("message", nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.ForeignKeyConstraint(["session_id"], ["screening_sessions.id"]),
        ],
    }


# Added columns are nullable, as the old column top-up made them (SQLite can't add a NOT NULL
# column without a default). Existing rows get these values for the columns that have a model
# default, instead of NULL.
_FILL = {
    "criteria_version": "1",
    "total_resumes": "0",
    "processed_count": "0",
    "qualified_count": "0",
    "total_input_tokens": "0",
    "total_output_tokens": "0",
    "total_cache_creation_tokens": "0",
    "total_cache_read_tokens": "0",
    "status": "draft",
    "blind_mode": "0",
}


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())
    for table, items in _tables().items():
        if table not in existing_tables:
            op.create_table(table, *items)
            continue
        present = {c["name"] for c in inspector.get_columns(table)}
        for col in items:
            if isinstance(col, sa.Column) and col.name not in present:
                op.add_column(
                    table, sa.Column(col.name, col.type, nullable=True, server_default=_FILL.get(col.name))
                )


def downgrade() -> None:
    # These tables (and the data in them) predate the migrations; never drop them.
    pass
