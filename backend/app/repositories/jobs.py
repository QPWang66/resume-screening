from datetime import UTC, datetime

from sqlalchemy import select as sa_select
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from app.db.tables import Job
from app.domain.enums import JobStatus
from app.domain.state import busy_conflict

INTERRUPTED_ERROR = "Interrupted too many times"
# SQLite's message when uq_jobs_active_session refuses a second queued/running job
_ACTIVE_JOB_TAKEN = "UNIQUE constraint failed: jobs.session_id"


def _now() -> datetime:
    return datetime.now(UTC)


class JobRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def enqueue(self, session_id: str, *, resumed: bool = False) -> Job:
        """Raises Conflict if the session already has a queued or running job. The failed flush
        spoils the unit of work: the caller must roll back."""
        job = Job(session_id=session_id, resumed=resumed)
        self.db.add(job)
        try:
            self.db.flush()
        except IntegrityError as e:
            if _ACTIVE_JOB_TAKEN not in str(e.orig):
                raise
            raise busy_conflict("start screening") from None
        return job

    def claim_next(self) -> Job | None:
        """Atomically move the oldest queued job to running; None if nothing was claimed.

        One guarded UPDATE ... RETURNING: if another worker takes the row first the status guard
        matches nothing, no id comes back, and we report no job."""
        oldest = (
            sa_select(col(Job.id))
            .where(col(Job.status) == JobStatus.QUEUED)
            .order_by(col(Job.created_at), col(Job.id))
            .limit(1)
            .scalar_subquery()
        )
        result = self.db.execute(
            update(Job)
            .where(col(Job.id) == oldest, col(Job.status) == JobStatus.QUEUED)
            .values(status=JobStatus.RUNNING, started_at=_now(), attempts=col(Job.attempts) + 1)
            .returning(col(Job.id))
            .execution_options(synchronize_session=False)
        )
        claimed = result.all()
        if len(claimed) != 1:  # the guarded UPDATE touched exactly one row, or we lost the race
            return None
        return self.db.exec(
            select(Job).where(Job.id == claimed[0][0]).execution_options(populate_existing=True)
        ).one()

    def _finish(self, id: str, status: JobStatus, error: str | None = None) -> None:
        job = self.db.get(Job, id)
        if job is None:
            return
        job.status = status
        job.error = error
        job.finished_at = _now()
        self.db.add(job)
        self.db.flush()

    def mark_done(self, id: str) -> None:
        self._finish(id, JobStatus.DONE)

    def mark_failed(self, id: str, error: str) -> None:
        self._finish(id, JobStatus.FAILED, error)

    def active_for_session(self, session_id: str) -> Job | None:
        return self.db.exec(
            select(Job)
            .where(
                Job.session_id == session_id,
                col(Job.status).in_([JobStatus.QUEUED, JobStatus.RUNNING]),
            )
            .order_by(col(Job.created_at))
        ).first()

    def running(self) -> list[Job]:
        return list(self.db.exec(select(Job).where(col(Job.status) == JobStatus.RUNNING)).all())

    def requeue_interrupted(self, max_attempts: int) -> list[Job]:
        """Jobs left running by a dead process: retry them, or fail those out of attempts."""
        requeued: list[Job] = []
        for job in self.running():
            if job.attempts < max_attempts:
                job.status = JobStatus.QUEUED
                job.resumed = True
                requeued.append(job)
            else:
                job.status = JobStatus.FAILED
                job.error = INTERRUPTED_ERROR
                job.finished_at = _now()
            self.db.add(job)
        self.db.flush()
        return requeued
