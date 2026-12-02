import asyncio
import time

from sqlmodel import Session

from app.config import settings
from app.db.engine import engine
from app.db.tables import Candidate, ScreeningSession
from app.domain.models import ScoreResult
from app.domain.usage import TokenUsage
from app.services import batch_processor

USAGE = TokenUsage(10, 5)
RESULT = ScoreResult.model_validate(
    {
        "passed_dealbreakers": True,
        "rejection_reason": None,
        "final_score": 80,
        "one_liner": "ok",
        "category_scores": {},
        "strengths": [],
        "concerns": [],
        "highlights": [],
    }
)


def _seed(db, make_session, n):
    sid = make_session(db, status="processing")
    for i in range(1, n + 1):
        db.add(Candidate(session_id=sid, filename=f"r{i}.docx", original_text=f"resume-{i}"))
    db.commit()
    return sid


def _load(sid):
    with Session(engine) as s:
        sess = s.get(ScreeningSession, sid)
        cands = s.query(Candidate).filter(Candidate.session_id == sid).all()
        by_text = {c.original_text: c for c in cands}
        s.expunge_all()
        return sess, by_text


def test_scores_run_concurrently(client, llm_registry, db, make_session, monkeypatch):
    in_flight = 0
    peak = 0
    events = []

    async def fake(provider, text, criteria):
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        events.append(("start", text))
        await asyncio.sleep(0.2)
        events.append(("end", text))
        in_flight -= 1
        return RESULT, USAGE

    monkeypatch.setattr(batch_processor, "score_resume", fake)
    sid = _seed(db, make_session, 6)

    t0 = time.perf_counter()
    asyncio.run(batch_processor._process_session_async(sid, llm_registry))
    elapsed = time.perf_counter() - t0

    sess, cands = _load(sid)
    assert elapsed < 0.8, elapsed
    assert 2 <= peak <= settings.SCORING_CONCURRENCY, peak
    # Cache warm-up: the first call finishes before any other starts
    assert events[0][0] == "start" and events[1] == ("end", events[0][1]), events[:3]
    assert all(c.processed_at is not None for c in cands.values())
    assert sess.processed_count == 6
    assert sess.total_input_tokens == 60


def test_one_failure_does_not_stop_batch(client, llm_registry, db, make_session, monkeypatch):
    async def fake(provider, text, criteria):
        await asyncio.sleep(0.05)
        if text == "resume-2":
            raise RuntimeError("boom")
        return RESULT, USAGE

    monkeypatch.setattr(batch_processor, "score_resume", fake)
    sid = _seed(db, make_session, 6)

    asyncio.run(batch_processor._process_session_async(sid, llm_registry))

    sess, cands = _load(sid)
    assert sess.processed_count == 5
    assert sess.status == "completed"
    assert cands["resume-2"].processed_at is None


FAIL_WARNING = "AI scoring failed. Re-run screening to retry."


def test_failed_scoring_is_visible_in_results(client, llm_registry, db, make_session, monkeypatch):
    async def fake(provider, text, criteria):
        if text == "resume-2":
            raise RuntimeError("boom")
        return RESULT, USAGE

    monkeypatch.setattr(batch_processor, "score_resume", fake)
    sid = _seed(db, make_session, 3)

    asyncio.run(batch_processor._process_session_async(sid, llm_registry))

    sess, cands = _load(sid)
    assert sess.processed_count == 2
    assert cands["resume-2"].extraction_warning == FAIL_WARNING
    res = client.get(f"/api/screening/{sid}/results").json()
    failed = [c for c in res["candidates"] if c["id"] == cands["resume-2"].id]
    assert len(failed) == 1
    assert failed[0]["skipped"] is True
    assert failed[0]["extraction_warning"] == FAIL_WARNING
    assert res["session"]["skipped_count"] == 1


def test_reprocess_clears_stale_ai_output(client, llm_registry, db, make_session, monkeypatch):
    async def fake(provider, text, criteria):
        return RESULT, USAGE

    monkeypatch.setattr(batch_processor, "score_resume", fake)
    sid = _seed(db, make_session, 3)
    asyncio.run(batch_processor._process_session_async(sid, llm_registry))

    with Session(engine) as s:
        sess = s.get(ScreeningSession, sid)
        sess.insights = {"summary": "old"}
        sess.status = "criteria_updated"
        s.add(sess)
        cands = s.query(Candidate).filter(Candidate.session_id == sid).all()
        for c in cands:
            c.interview_questions = [{"question": "q"}]
            c.decision = "shortlist"
            c.notes = "keep me"
            assert c.scored_model and c.scored_criteria_version is not None
        cands[0].extraction_warning = FAIL_WARNING
        cands[1].extraction_warning = "OCR used"
        failed_id, ocr_id = cands[0].id, cands[1].id
        s.add_all(cands)
        s.commit()

    r = client.post(f"/api/screening/{sid}/process")
    assert r.status_code == 200, r.text

    with Session(engine) as s:
        sess = s.get(ScreeningSession, sid)
        assert sess.insights is None
        for c in s.query(Candidate).filter(Candidate.session_id == sid).all():
            assert c.interview_questions is None
            assert c.scored_model is None
            assert c.scored_criteria_version is None
            assert c.decision == "shortlist"
            assert c.notes == "keep me"
        assert s.get(Candidate, failed_id).extraction_warning is None
        assert s.get(Candidate, ocr_id).extraction_warning == "OCR used"


def test_process_route_queues_the_job_and_wakes_the_worker(client, run_jobs, db, make_session, monkeypatch):
    from sqlmodel import select

    from app.db.tables import Job
    from app.services import scoring

    sid = make_session(db)
    text = f"resume for {sid}"  # unique: run_jobs() also runs jobs other tests left queued
    db.add(Candidate(session_id=sid, filename="a.docx", original_text=text))
    db.commit()
    seen = []

    async def fake(provider, resume_text, criteria):
        if resume_text == text:
            with Session(engine) as s:
                seen.append(s.get(ScreeningSession, sid).status)
        return RESULT, USAGE

    monkeypatch.setattr(scoring, "score_resume", fake)
    woken = []
    monkeypatch.setattr(client.app.state.worker, "wake", lambda: woken.append(True))

    def jobs():
        with Session(engine) as s:
            return [j.status for j in s.exec(select(Job).where(Job.session_id == sid)).all()]

    r = client.post(f"/api/screening/{sid}/process")
    assert r.json() == {"status": "processing_started", "is_reprocess": False}
    assert woken == [True]  # the request returns at once; the worker does the scoring
    assert jobs() == ["queued"]
    assert _load(sid)[0].status == "queued"

    run_jobs()

    assert seen == ["processing"]
    assert _load(sid)[0].status == "completed"
    assert jobs() == ["done"]


def test_process_route_refuses_busy_or_empty_sessions(client, db, make_session):
    busy = _seed(db, make_session, 1)  # seeded as processing
    r = client.post(f"/api/screening/{busy}/process")
    assert r.status_code == 409 and r.json()["detail"] == "Cannot start screening while screening is running"
    empty = make_session(db)
    r = client.post(f"/api/screening/{empty}/process")
    assert r.status_code == 409 and r.json()["detail"] == "Upload at least one resume first"
    assert client.post("/api/screening/nope/process").status_code == 404


def test_crash_fails_session_and_its_job(client, llm_registry, db, make_session, monkeypatch):
    from app.db.tables import Job

    sid = _seed(db, make_session, 1)
    job = Job(session_id=sid)
    db.add(job)
    db.commit()

    async def boom(session_id, llm):
        raise RuntimeError("bug")

    monkeypatch.setattr(batch_processor, "_process_session_async", boom)
    asyncio.run(batch_processor.process_session_background(sid, llm_registry))

    with Session(engine) as s:
        assert s.get(ScreeningSession, sid).status == "failed"
        failed = s.get(Job, job.id)
        assert (failed.status, failed.error) == ("failed", "RuntimeError")


def test_scoring_failure_keeps_real_extraction_warning():
    c = Candidate(session_id="x", filename="a.pdf", extraction_warning="OCR used")
    batch_processor.mark_scoring_failed(c)
    assert c.extraction_warning == f"OCR used {FAIL_WARNING}"
    batch_processor.mark_scoring_failed(c)  # idempotent
    assert c.extraction_warning == f"OCR used {FAIL_WARNING}"
    batch_processor.clear_scoring_failed(c)
    assert c.extraction_warning == "OCR used"


def test_successful_score_clears_stale_failure_warning(client, llm_registry, db, make_session, monkeypatch):
    async def fake(provider, text, criteria):
        return RESULT, USAGE

    monkeypatch.setattr(batch_processor, "score_resume", fake)
    sid = _seed(db, make_session, 2)
    for c in db.query(Candidate).filter(Candidate.session_id == sid).all():
        c.extraction_warning = FAIL_WARNING
        db.add(c)
    db.commit()

    asyncio.run(batch_processor._process_session_async(sid, llm_registry))

    _, cands = _load(sid)
    assert all(c.processed_at is not None for c in cands.values())
    assert all(c.extraction_warning is None for c in cands.values())


def test_background_task_runs_on_server_loop():
    # A sync wrapper using asyncio.run in a worker thread hangs forever on real servers:
    # the shared async LLM client's pooled connections belong to the server's loop.
    import inspect

    assert inspect.iscoroutinefunction(batch_processor.process_session_background)
