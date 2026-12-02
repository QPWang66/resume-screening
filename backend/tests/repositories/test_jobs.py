from datetime import UTC, datetime, timedelta

from app.db.tables import Job
from app.domain.enums import JobStatus
from app.repositories.jobs import JobRepository


def test_claim_next_is_fifo_and_exclusive(rdb, sess):
    repo = JobRepository(rdb)
    a = repo.enqueue(sess.id)
    b = repo.enqueue(sess.id)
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
    spent = repo.enqueue(sess.id)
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
