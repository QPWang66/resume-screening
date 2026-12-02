"""JobWorker and ScoringRunner on an isolated database: the loop, restart recovery, crashes.

Every wait on the worker is bounded by WAIT and fails loudly; no test asserts on elapsed time."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, SQLModel, select

from app.db.engine import make_engine
from app.db.tables import Candidate, Job, ScreeningSession
from app.domain.enums import JobStatus, SessionStatus
from app.domain.errors import LLMBadOutput
from app.domain.models import ScoreResult
from app.domain.usage import TokenUsage
from app.domain.warnings import SCORING_FAILED_WARNING
from app.llm.registry import LLMRegistry
from app.repositories.jobs import JobRepository
from app.services import scoring
from app.services.processing import ProcessingService
from app.services.scoring import ScoringRunner
from app.workers.job_worker import JobWorker

WAIT = 5.0  # generous bound on any wait for the worker; hitting it means the test failed
MAX_ATTEMPTS = 3
RESULT = ScoreResult(passed_dealbreakers=True, final_score=80, one_liner="ok")


@pytest.fixture
def engine(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'worker.db'}")
    SQLModel.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def llm(llm_registry, fake_llm) -> LLMRegistry:
    """The app's registry with a fake provider; it only answers the pool-insights call here
    (scoring itself is patched per test)."""
    fake_llm(lambda system, user: {"summary": "Pool summary"})
    return llm_registry


@pytest.fixture
def scored(monkeypatch):
    """Records each resume text sent for scoring; replies RESULT. Returns the list of texts."""
    texts: list[str] = []

    async def fake(provider, text, criteria):
        texts.append(text)
        return RESULT, TokenUsage(10, 5)

    monkeypatch.setattr(scoring, "score_resume", fake)
    return texts


def _worker(engine, llm, **kw) -> JobWorker:
    kw.setdefault("poll_seconds", 60.0)  # anything the tests see happen was woken, not polled
    return JobWorker(engine, ScoringRunner(engine, llm, concurrency=3), MAX_ATTEMPTS, **kw)


def _seed(engine, status: SessionStatus, n: int = 2, **session_fields) -> str:
    with Session(engine) as db:
        s = ScreeningSession(job_description="jd", keep_count=3, status=status, **session_fields)
        db.add(s)
        db.add_all(
            Candidate(session_id=s.id, filename=f"r{i}.docx", original_text=f"resume-{i}")
            for i in range(1, n + 1)
        )
        db.commit()
        return s.id


def _add_job(engine, sid: str, **fields) -> str:
    with Session(engine) as db:
        job = Job(session_id=sid, **fields)
        db.add(job)
        db.commit()
        return job.id


def _session(engine, sid: str) -> ScreeningSession:
    with Session(engine) as db:
        s = db.get(ScreeningSession, sid)
        db.expunge_all()
        return s


def _jobs(engine, sid: str) -> list[Job]:
    with Session(engine) as db:
        jobs = list(db.exec(select(Job).where(Job.session_id == sid).order_by(Job.created_at)).all())
        db.expunge_all()
        return jobs


def _candidates(engine, sid: str) -> dict[str, Candidate]:
    with Session(engine) as db:
        cands = db.exec(select(Candidate).where(Candidate.session_id == sid)).all()
        db.expunge_all()
        return {c.original_text: c for c in cands}


async def _until(check, what: str) -> None:
    """Poll a DB condition while the worker runs on this loop; fail loudly after WAIT."""

    async def poll():
        while not check():  # noqa: ASYNC110 (the condition is in the database, not an Event)
            await asyncio.sleep(0.01)

    try:
        await asyncio.wait_for(poll(), WAIT)
    except TimeoutError:
        pytest.fail(f"Timed out waiting for {what}")


def _finished(engine, *sids: str):
    return lambda: all(
        jobs and all(j.status in (JobStatus.DONE, JobStatus.FAILED) for j in jobs)
        for jobs in (_jobs(engine, sid) for sid in sids)
    )


def test_worker_runs_queued_job_to_completion(engine, llm, scored):
    sid = _seed(engine, SessionStatus.DRAFT)
    worker = _worker(engine, llm)

    async def scenario():
        await worker.start()
        try:
            with Session(engine) as db:
                ProcessingService(db).request_run(sid)  # commits
            await asyncio.to_thread(worker.wake)  # sync routes call it from the threadpool
            await _until(_finished(engine, sid), "the job to finish")
        finally:
            await worker.stop()

    asyncio.run(scenario())

    s = _session(engine, sid)
    assert (s.status, s.processed_count, s.qualified_count) == (SessionStatus.COMPLETED, 2, 2)
    assert s.insights == {"summary": "Pool summary", "common_gaps": [], "standouts": []}
    assert s.total_input_tokens == 2 * 10 + 10  # insights usage included
    [job] = _jobs(engine, sid)
    assert (job.status, job.attempts, job.error) == (JobStatus.DONE, 1, None)
    assert job.finished_at is not None
    assert sorted(scored) == ["resume-1", "resume-2"]


def test_two_sessions_score_in_parallel(engine, llm, monkeypatch):
    # Each session has one resume, so each job makes exactly one scoring call. Both calls must be
    # in flight at once to get past the barrier: jobs run one after another would time out.
    barrier = asyncio.Barrier(2)
    timeouts: list[str] = []

    async def fake(provider, text, criteria):
        try:
            await asyncio.wait_for(barrier.wait(), WAIT)
        except TimeoutError:
            timeouts.append(text)
            raise
        return RESULT, TokenUsage(10, 5)

    monkeypatch.setattr(scoring, "score_resume", fake)
    a = _seed(engine, SessionStatus.QUEUED, n=1)
    b = _seed(engine, SessionStatus.QUEUED, n=1)
    _add_job(engine, a)
    _add_job(engine, b)
    worker = _worker(engine, llm)

    async def scenario():
        await worker.start()
        try:
            await _until(_finished(engine, a, b), "both jobs to finish")
        finally:
            await worker.stop()

    asyncio.run(scenario())

    assert timeouts == [], "jobs did not score in parallel"
    for sid in (a, b):
        assert _session(engine, sid).status == SessionStatus.COMPLETED
        assert _session(engine, sid).processed_count == 1


def _seed_partly_scored(engine, *, scored_at: datetime | None = None) -> str:
    """A run requested a minute ago: resume-1 scored at the current criteria (v2), resume-2 at an
    old version, resume-3 not yet. `scored_at`: when resume-1 and resume-2 were scored (default now)."""
    now = datetime.now(UTC)
    sid = _seed(
        engine, SessionStatus.QUEUED, n=3, criteria_version=2, criteria_locked_at=now - timedelta(minutes=1)
    )
    with Session(engine) as db:
        cands = {c.original_text: c for c in db.exec(select(Candidate)).all()}
        now = scored_at or now
        c1, c2 = cands["resume-1"], cands["resume-2"]
        c1.processed_at, c1.scored_criteria_version, c1.passed_dealbreakers = now, 2, True
        c2.processed_at, c2.scored_criteria_version, c2.passed_dealbreakers = now, 1, False
        db.add_all([c1, c2])
        db.commit()
    return sid


def test_resumed_job_skips_scored_candidates(engine, llm, scored):
    sid = _seed_partly_scored(engine)
    _add_job(engine, sid, resumed=True)

    asyncio.run(_worker(engine, llm).run_until_idle())

    assert sorted(scored) == ["resume-2", "resume-3"]
    s = _session(engine, sid)
    assert (s.status, s.processed_count, s.qualified_count) == (SessionStatus.COMPLETED, 3, 3)
    assert all(c.scored_criteria_version == 2 for c in _candidates(engine, sid).values())


def test_resumed_job_rescores_what_an_earlier_run_scored(engine, llm, scored):
    # Re-run of a completed session with the same criteria (e.g. after switching model), then the
    # server stopped: resume-1's score is from the previous run, so the resumed job redoes it
    sid = _seed_partly_scored(engine, scored_at=datetime.now(UTC) - timedelta(hours=1))
    _add_job(engine, sid, resumed=True)

    asyncio.run(_worker(engine, llm).run_until_idle())

    assert sorted(scored) == ["resume-1", "resume-2", "resume-3"]
    assert _session(engine, sid).processed_count == 3


def test_user_rerun_rescores_everyone(engine, llm, scored):
    sid = _seed_partly_scored(engine)
    _add_job(engine, sid, resumed=False)

    asyncio.run(_worker(engine, llm).run_until_idle())

    assert sorted(scored) == ["resume-1", "resume-2", "resume-3"]
    s = _session(engine, sid)
    assert (s.status, s.processed_count, s.qualified_count) == (SessionStatus.COMPLETED, 3, 3)


@pytest.mark.parametrize("status", [SessionStatus.PROCESSING, SessionStatus.QUEUED])
def test_orphaned_session_is_requeued(engine, llm, scored, status):
    # A session left busy with no job row (e.g. the old background task died with the process)
    sid = _seed(engine, status)
    worker = _worker(engine, llm)

    async def scenario():
        await worker.start()
        try:
            await _until(_finished(engine, sid), "the recovered job to finish")
        finally:
            await worker.stop()

    asyncio.run(scenario())

    [job] = _jobs(engine, sid)
    assert (job.status, job.resumed) == (JobStatus.DONE, True)
    assert _session(engine, sid).status == SessionStatus.COMPLETED
    assert sorted(scored) == ["resume-1", "resume-2"]


def test_interrupted_job_resumes_where_it_stopped(engine, llm, scored):
    sid = _seed_partly_scored(engine)
    with Session(engine) as db:
        db.get(ScreeningSession, sid).status = SessionStatus.PROCESSING
        db.commit()
    job_id = _add_job(engine, sid, status=JobStatus.RUNNING, attempts=1)
    worker = _worker(engine, llm)

    async def scenario():
        await worker.start()
        try:
            await _until(_finished(engine, sid), "the re-queued job to finish")
        finally:
            await worker.stop()

    asyncio.run(scenario())

    [job] = _jobs(engine, sid)
    assert (job.id, job.status, job.resumed, job.attempts) == (job_id, JobStatus.DONE, True, 2)
    assert sorted(scored) == ["resume-2", "resume-3"]
    assert _session(engine, sid).status == SessionStatus.COMPLETED


def test_interrupted_too_often_fails_session(engine, llm, scored):
    sid = _seed(engine, SessionStatus.PROCESSING)
    _add_job(engine, sid, status=JobStatus.RUNNING, attempts=MAX_ATTEMPTS)
    worker = _worker(engine, llm)

    async def scenario():
        await worker.start()  # recovery runs before start() returns
        await worker.stop()

    asyncio.run(scenario())

    [job] = _jobs(engine, sid)  # failed, and not replaced by a fresh job
    assert (job.status, job.error) == (JobStatus.FAILED, "Interrupted too many times")
    assert _session(engine, sid).status == SessionStatus.FAILED
    assert scored == []


def test_bad_llm_output_marks_candidate_failed_and_continues(engine, llm, monkeypatch):
    async def fake(provider, text, criteria):
        if text == "resume-2":
            raise LLMBadOutput("The AI reply did not match the expected format")
        return RESULT, TokenUsage(10, 5)

    monkeypatch.setattr(scoring, "score_resume", fake)
    sid = _seed(engine, SessionStatus.QUEUED, n=3)
    _add_job(engine, sid)

    asyncio.run(_worker(engine, llm).run_until_idle())

    cands = _candidates(engine, sid)
    assert cands["resume-2"].processed_at is None
    assert cands["resume-2"].extraction_warning == SCORING_FAILED_WARNING
    assert all(cands[t].processed_at is not None for t in ("resume-1", "resume-3"))
    s = _session(engine, sid)
    assert (s.status, s.processed_count) == (SessionStatus.COMPLETED, 2)
    assert [j.status for j in _jobs(engine, sid)] == [JobStatus.DONE]


def test_crash_marks_session_failed(engine, caplog):
    class CrashingRunner:
        async def run(self, job):
            raise RuntimeError("bug")

    sid = _seed(engine, SessionStatus.QUEUED)
    _add_job(engine, sid)
    worker = JobWorker(engine, CrashingRunner(), MAX_ATTEMPTS)

    with caplog.at_level("ERROR"):
        asyncio.run(worker.run_until_idle())

    [job] = _jobs(engine, sid)
    assert (job.status, job.error) == (JobStatus.FAILED, "RuntimeError")
    assert _session(engine, sid).status == SessionStatus.FAILED
    [record] = [r for r in caplog.records if r.name == "app.workers.job_worker"]
    assert record.exc_info is not None and sid in record.getMessage()


def test_job_stays_running_when_marking_it_done_fails(engine, llm, scored, monkeypatch, caplog):
    sid = _seed(engine, SessionStatus.QUEUED)
    _add_job(engine, sid)

    def locked(self, job_id):
        raise OperationalError("UPDATE jobs", {}, Exception("database is locked"))

    monkeypatch.setattr(JobRepository, "mark_done", locked)
    with caplog.at_level("ERROR"):
        asyncio.run(_worker(engine, llm).run_until_idle())  # raises nothing

    assert _session(engine, sid).status == SessionStatus.COMPLETED
    assert [j.status for j in _jobs(engine, sid)] == [JobStatus.RUNNING]  # the next start closes it
    assert any("Could not mark job" in r.getMessage() for r in caplog.records)


def test_failed_commit_cancels_and_awaits_the_calls_still_running(engine, llm, monkeypatch):
    sid = _seed(engine, SessionStatus.QUEUED, n=4)
    calls: list[str] = []
    cancelled: list[str] = []

    async def score(provider, text, criteria):
        calls.append(text)
        if len(calls) <= 2:
            return RESULT, TokenUsage.ZERO
        try:
            await asyncio.Event().wait()  # the last two never finish on their own
        except asyncio.CancelledError:
            cancelled.append(text)
            raise

    applied = []

    def apply_then_fail(c, *args):
        applied.append(c.id)
        if len(applied) == 2:
            raise RuntimeError("commit failed")

    monkeypatch.setattr(scoring, "score_resume", score)
    monkeypatch.setattr(scoring, "_apply", apply_then_fail)

    async def scenario():
        with pytest.raises(RuntimeError):
            await ScoringRunner(engine, llm, concurrency=3).run(Job(session_id=sid))
        return sorted(cancelled)  # read before anything else gets a turn on the loop

    assert asyncio.run(scenario()) == sorted(calls[2:])
    assert len(calls) == 4


def test_stop_leaves_job_running_for_the_next_start(engine, llm, monkeypatch):
    started = asyncio.Event()

    async def hang(provider, text, criteria):
        started.set()
        await asyncio.Event().wait()  # until cancelled by stop()

    monkeypatch.setattr(scoring, "score_resume", hang)
    sid = _seed(engine, SessionStatus.QUEUED)
    _add_job(engine, sid)
    worker = _worker(engine, llm)

    async def first_process():
        await worker.start()
        try:
            await asyncio.wait_for(started.wait(), WAIT)
        finally:
            await worker.stop()

    asyncio.run(first_process())

    [job] = _jobs(engine, sid)
    assert (job.status, job.attempts) == (JobStatus.RUNNING, 1)
    assert _session(engine, sid).status == SessionStatus.PROCESSING

    async def ok(provider, text, criteria):
        return RESULT, TokenUsage(10, 5)

    monkeypatch.setattr(scoring, "score_resume", ok)
    worker = _worker(engine, llm)

    async def second_process():
        await worker.start()
        try:
            await _until(_finished(engine, sid), "the resumed job to finish")
        finally:
            await worker.stop()

    asyncio.run(second_process())

    [job] = _jobs(engine, sid)
    assert (job.status, job.resumed, job.attempts) == (JobStatus.DONE, True, 2)
    assert _session(engine, sid).status == SessionStatus.COMPLETED


def test_job_for_a_session_that_is_no_longer_busy_does_nothing(engine, llm, scored):
    # E.g. the process died after the run completed the session but before the job was closed
    sid = _seed(engine, SessionStatus.COMPLETED)
    _add_job(engine, sid, resumed=True)

    asyncio.run(_worker(engine, llm).run_until_idle())

    assert scored == []
    assert [j.status for j in _jobs(engine, sid)] == [JobStatus.DONE]
    assert _session(engine, sid).status == SessionStatus.COMPLETED
