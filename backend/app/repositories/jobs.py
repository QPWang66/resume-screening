from datetime import UTC, datetime

from sqlalchemy import select as sa_select
from sqlalchemy import update
from sqlmodel import Session, col, select

from app.db.tables import Job
from app.domain.enums import JobStatus

INTERRUPTED_ERROR = "Interrupted too many times"


def _now() -> datetime:
    return datetime.now(UTC)


class JobRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def enqueue(self, session_id: str, *, resumed: bool = False) -> Job:
        job = Job(session_id=session_id, resumed=resumed)
        self.db.add(job)
        self.db.flush()
        return job

    def claim_next(self) -> Job | None:
        """Atomically move the oldest queued job to running; None if nothing was claimed.

        One guarded UPDATE: if another worker takes the row first the status guard matches
        nothing, rowcount is 0, and we report no job."""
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

    def requeue_interrupted(self, max_attempts: int) -> list[Job]:
        """Jobs left running by a dead process: retry them, or fail those out of attempts."""
        running = self.db.exec(select(Job).where(col(Job.status) == JobStatus.RUNNING)).all()
        requeued: list[Job] = []
        for job in running:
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
