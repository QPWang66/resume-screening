"""At most one queued or running job per session

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTIVE = "status IN ('queued', 'running')"


def upgrade() -> None:
    # The index below can't be built over duplicates: keep each session's oldest active job
    op.execute(
        sa.text(
            "UPDATE jobs SET status = 'failed', error = 'Duplicate of an earlier run', "
            "finished_at = CURRENT_TIMESTAMP WHERE id IN ("
            "  SELECT id FROM ("
            "    SELECT id, ROW_NUMBER() OVER (PARTITION BY session_id ORDER BY created_at, id) AS n"
            f"    FROM jobs WHERE {ACTIVE}"
            "  ) WHERE n > 1"
            ")"
        )
    )
    op.create_index(
        "uq_jobs_active_session", "jobs", ["session_id"], unique=True, sqlite_where=sa.text(ACTIVE)
    )


def downgrade() -> None:
    op.drop_index("uq_jobs_active_session", table_name="jobs")
