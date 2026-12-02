"""Runs queued scoring jobs on the server's own event loop.

Jobs are rows in the database, so a run cut short by a restart is picked up again on the next
start. The loop has to stay on the server's loop: the async LLM clients' pooled connections
belong to it, and awaiting them from another loop hangs.

Tests drive jobs deterministically with `run_until_idle()` instead of the background loop."""

import asyncio
import contextlib
import logging

from sqlalchemy import Engine

from app.db.engine import session_scope
from app.db.tables import Job, ScreeningSession
from app.domain.enums import JobStatus, SessionStatus
from app.domain.state import BUSY, transition
from app.repositories.jobs import JobRepository
from app.repositories.sessions import SessionRepository
from app.services.scoring import ScoringRunner

logger = logging.getLogger(__name__)


class JobWorker:
    def __init__(
        self, engine: Engine, runner: ScoringRunner, max_attempts: int, poll_seconds: float = 2.0
    ) -> None:
        self._engine = engine
        self._runner = runner
        self._max_attempts = max_attempts
        self._poll_seconds = poll_seconds
        self._wake = asyncio.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._main: asyncio.Task[None] | None = None
        self._running: set[asyncio.Task[None]] = set()

    async def start(self) -> None:
        """Recover what the last process left behind, then start claiming jobs."""
        self._recover()
        self._loop = asyncio.get_running_loop()
        self._main = asyncio.create_task(self._claim_loop(), name="job-worker")

    def wake(self) -> None:
        """A job was queued: claim it now rather than at the next poll. Safe from any thread."""
        loop = self._loop
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(self._wake.set)

    async def stop(self) -> None:
        """Cancel the loop and any running jobs. Their rows stay `running`; the next start re-queues
        them. Safe to call twice."""
        tasks = [t for t in (self._main, *self._running) if t is not None]
        self._main, self._loop = None, None
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def run_until_idle(self) -> None:
        """Run queued jobs until none are left, without the background loop (tests, scripts).
        Jobs claimed together run in parallel, as the loop runs them."""
        while claimed := self._claim_all():
            await asyncio.gather(*(self._run_job(job) for job in claimed))

    def _recover(self) -> None:
        with session_scope(self._engine) as db:
            jobs, sessions = JobRepository(db), SessionRepository(db)
            interrupted = jobs.running()
            jobs.requeue_interrupted(self._max_attempts)
            for job in interrupted:  # the same objects, now queued again or failed
                s = db.get(ScreeningSession, job.session_id)
                if s is None or s.status not in BUSY:
                    continue
                if job.status == JobStatus.FAILED:
                    s.status = transition(s.status, SessionStatus.FAILED)
                elif s.status == SessionStatus.PROCESSING:
                    s.status = transition(s.status, SessionStatus.QUEUED)
                sessions.add(s)

            orphans = [s for s in sessions.busy() if jobs.active_for_session(s.id) is None]
            for s in orphans:  # busy with no job: the run was lost (e.g. the old in-request runner)
                if s.status == SessionStatus.PROCESSING:
                    s.status = transition(s.status, SessionStatus.QUEUED)
                sessions.add(s)
                jobs.enqueue(s.id, resumed=True)
            db.commit()
        if interrupted or orphans:
            logger.info(
                "Recovered %d interrupted job(s) and %d session(s) without a job",
                len(interrupted),
                len(orphans),
            )

    async def _claim_loop(self) -> None:
        while True:
            self._wake.clear()  # before claiming, so a wake() during the claim isn't lost
            try:
                claimed = self._claim_all()
            except Exception:
                logger.exception("Claiming jobs failed; retrying at the next poll")
                claimed = []
            for job in claimed:
                task = asyncio.create_task(self._run_job(job), name=f"job-{job.id}")
                self._running.add(task)
                task.add_done_callback(self._running.discard)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), self._poll_seconds)

    def _claim_all(self) -> list[Job]:
        claimed: list[Job] = []
        with session_scope(self._engine) as db:
            jobs = JobRepository(db)
            while (job := jobs.claim_next()) is not None:
                db.commit()
                db.refresh(job)
                db.expunge(job)  # handed to its own task, which opens its own session
                claimed.append(job)
        return claimed

    async def _run_job(self, job: Job) -> None:
        try:
            await self._runner.run(job)
        except Exception as e:
            # The traceback carries no resume text or model output: the LLM layer raises its errors
            # `from None`, and SQL errors hide their parameters (see make_engine)
            logger.exception("Scoring job %s for session %s crashed", job.id, job.session_id)
            self._fail(job, type(e).__name__)
            return
        try:
            with session_scope(self._engine) as db:
                JobRepository(db).mark_done(job.id)
                db.commit()
        except Exception:
            # The run itself finished: the job stays `running` and the next start closes it
            logger.exception("Could not mark job %s done", job.id)

    def _fail(self, job: Job, error: str) -> None:
        """Without this the session would sit in `processing` and the UI would spin forever."""
        try:
            with session_scope(self._engine) as db:
                JobRepository(db).mark_failed(job.id, error)
                s = db.get(ScreeningSession, job.session_id)
                if s is not None and s.status in BUSY:
                    s.status = transition(s.status, SessionStatus.FAILED)
                    db.add(s)
                db.commit()
        except Exception:
            logger.exception("Could not record the failure of job %s", job.id)
