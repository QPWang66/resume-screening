from datetime import UTC, datetime

import pytest
from sqlmodel import select

from app.db.tables import Candidate, Job, ScreeningSession
from app.domain.enums import JobStatus, SessionStatus
from app.domain.errors import Conflict
from app.domain.warnings import SCORING_FAILED_WARNING
from app.repositories.jobs import JobRepository
from app.services.processing import ProcessingService


def _service(db) -> ProcessingService:
    return ProcessingService(db, JobRepository(db))


def _jobs(db, sid) -> list[Job]:
    return list(db.exec(select(Job).where(Job.session_id == sid)).all())


def _seed(db, make_session, **fields) -> str:
    sid = make_session(db, **fields)
    db.add(Candidate(session_id=sid, filename="a.docx", original_text="resume"))
    db.commit()
    return sid


def test_request_run_queues_session_and_enqueues_job(db, make_session):
    sid = _seed(db, make_session)
    run = _service(db).request_run(sid)
    assert run.is_reprocess is False
    db.expire_all()
    s = db.get(ScreeningSession, sid)
    assert s.status == SessionStatus.QUEUED and s.criteria_locked_at is not None
    assert [(j.status, j.resumed) for j in _jobs(db, sid)] == [(JobStatus.QUEUED, False)]


def test_request_run_twice_conflicts_and_creates_one_job(db, make_session):
    sid = _seed(db, make_session)
    _service(db).request_run(sid)
    with pytest.raises(Conflict, match="start screening"):
        _service(db).request_run(sid)
    assert len(_jobs(db, sid)) == 1


def test_request_run_without_resumes_conflicts(db, make_session):
    sid = make_session(db)
    with pytest.raises(Conflict, match="Upload at least one resume first"):
        _service(db).request_run(sid)
    db.expire_all()
    assert db.get(ScreeningSession, sid).status == SessionStatus.DRAFT
    assert _jobs(db, sid) == []


def test_rerun_after_criteria_update_resets_scores(db, make_session):
    sid = make_session(
        db,
        status=SessionStatus.CRITERIA_UPDATED,
        processed_count=1,
        qualified_count=1,
        insights={"summary": "old"},
    )
    db.add(
        Candidate(
            session_id=sid,
            filename="a.docx",
            original_text="resume",
            final_score=80,
            passed_dealbreakers=True,
            processed_at=datetime.now(UTC),
            scored_model="fake:m",
            extraction_warning=SCORING_FAILED_WARNING,
            decision="shortlist",
        )
    )
    db.commit()

    assert _service(db).request_run(sid).is_reprocess is True

    db.expire_all()
    s = db.get(ScreeningSession, sid)
    assert (s.processed_count, s.qualified_count, s.insights) == (0, 0, None)
    c = db.exec(select(Candidate).where(Candidate.session_id == sid)).one()
    assert (c.final_score, c.processed_at, c.scored_model, c.extraction_warning) == (None, None, None, None)
    assert c.decision == "shortlist"  # the reviewer's decision is kept


def test_rerun_of_completed_session_keeps_scores(db, make_session):
    sid = make_session(db, status=SessionStatus.COMPLETED)
    db.add(Candidate(session_id=sid, filename="a.docx", original_text="resume", final_score=80))
    db.commit()
    assert _service(db).request_run(sid).is_reprocess is False
    db.expire_all()
    assert db.exec(select(Candidate).where(Candidate.session_id == sid)).one().final_score == 80


def test_request_run_conflicts_when_an_active_job_slipped_past_the_status_check(db, make_session):
    # Two requests that both passed ensure_idle: the database lets only one job in
    sid = _seed(db, make_session, status=SessionStatus.COMPLETED)
    db.add(Job(session_id=sid))
    db.commit()

    with pytest.raises(Conflict, match=r"^Cannot start screening while screening is running$"):
        _service(db).request_run(sid)

    db.expire_all()
    assert db.get(ScreeningSession, sid).status == SessionStatus.COMPLETED  # rolled back
    assert len(_jobs(db, sid)) == 1
