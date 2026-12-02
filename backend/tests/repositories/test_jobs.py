from datetime import UTC, datetime, timedelta

import pytest

from app.db.tables import Job, ScreeningSession
from app.domain.enums import JobStatus
from app.domain.errors import Conflict
from app.repositories.jobs import JobRepository


def _other_session(rdb) -> str:
    s = ScreeningSession(job_description="jd2", keep_count=3)
    rdb.add(s)
    rdb.commit()
    return s.id


def test_claim_next_is_fifo_and_exclusive(rdb, sess):
    repo = JobRepository(rdb)
    a = repo.enqueue(sess.id)
    b = repo.enqueue(_other_session(rdb))
    a.created_at = datetime.now(UTC) - timedelta(seconds=5)
    rdb.commit()

    first = repo.claim_next()
    second = repo.claim_next()
    assert first and second
    assert first.id == a.id and second.id == b.id
    assert first.status == JobStatus.RUNNING and first.attempts == 1
    assert first.started_at is not None
    assert repo.claim_next() is None


def test_requeue_interrupted_marks_resumed_and_caps_attempts(rdb, sess):
    repo = JobRepository(rdb)
    fresh = repo.enqueue(sess.id)
    spent = repo.enqueue(_other_session(rdb))
    rdb.commit()
    fresh.status = spent.status = JobStatus.RUNNING
    fresh.attempts, spent.attempts = 1, 3
    rdb.commit()

    requeued = repo.requeue_interrupted(max_attempts=3)
    rdb.commit()
    assert [j.id for j in requeued] == [fresh.id]
    rdb.refresh(fresh)
    rdb.refresh(spent)
    assert fresh.status == JobStatus.QUEUED and fresh.resumed is True
    assert spent.status == JobStatus.FAILED
    assert spent.error == "Interrupted too many times"
    assert spent.finished_at is not None


def test_done_failed_and_active(rdb, sess):
    repo = JobRepository(rdb)
    job = repo.enqueue(sess.id, resumed=True)
    assert job.resumed is True
    active = repo.active_for_session(sess.id)
    assert active is not None and active.id == job.id
    repo.mark_done(job.id)
    assert repo.active_for_session(sess.id) is None
    done = rdb.get(Job, job.id)
    assert done is not None and done.status == JobStatus.DONE
    other = repo.enqueue(sess.id)
    repo.mark_failed(other.id, "boom")
    rdb.refresh(other)
    assert other.status == JobStatus.FAILED and other.error == "boom"
    assert other.finished_at is not None


def test_one_active_job_per_session(rdb, sess):
    repo = JobRepository(rdb)
    first = repo.enqueue(sess.id)
    rdb.commit()

    with pytest.raises(Conflict, match=r"^Cannot start screening while screening is running$"):
        repo.enqueue(sess.id)
    rdb.rollback()

    claimed = repo.claim_next()  # queued -> running is the same row: still one active job
    assert claimed is not None and claimed.id == first.id
    rdb.commit()
    with pytest.raises(Conflict):
        repo.enqueue(sess.id)
    rdb.rollback()

    assert repo.requeue_interrupted(max_attempts=3)[0].id == first.id  # running -> queued, same row
    rdb.commit()
    repo.mark_done(first.id)
    rdb.commit()
    second = repo.enqueue(sess.id)  # the earlier run is finished: a new one may start
    rdb.commit()
    assert repo.active_for_session(sess.id).id == second.id


def test_enqueue_for_missing_session_is_not_a_conflict(rdb):
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):  # foreign key, not the one-active-job rule
        JobRepository(rdb).enqueue("no-such-session")
    rdb.rollback()
