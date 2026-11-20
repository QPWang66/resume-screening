import asyncio
import time

import pytest

from sqlmodel import Session

from app.database import engine
from app.models.candidate import Candidate
from app.models.session import ScreeningSession
from app.services import batch_processor

USAGE = {"input_tokens": 10, "output_tokens": 5,
         "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
USAGE_ZERO = dict.fromkeys(USAGE, 0)
RESULT = {"passed_dealbreakers": True, "rejection_reason": None, "final_score": 80,
          "one_liner": "ok", "category_scores": {}, "strengths": [], "concerns": [],
          "highlights": []}


@pytest.fixture(autouse=True)
def _no_real_insights(monkeypatch):
    # These tests are about scoring; keep the insights call off the real LLM
    async def fake_insights(criteria, candidates):
        return {"summary": "", "common_gaps": [], "standouts": []}, dict(USAGE_ZERO)
    monkeypatch.setattr(batch_processor, "generate_pool_insights", fake_insights)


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


def test_scores_run_concurrently(client, db, make_session, monkeypatch):
    async def fake(text, criteria):
        await asyncio.sleep(0.2)
        return dict(RESULT), dict(USAGE)

    monkeypatch.setattr(batch_processor, "score_resume", fake)
    sid = _seed(db, make_session, 6)

    t0 = time.perf_counter()
    asyncio.run(batch_processor._process_session_async(sid))
    elapsed = time.perf_counter() - t0

    sess, cands = _load(sid)
    assert elapsed < 0.8, elapsed
    assert all(c.processed_at is not None for c in cands.values())
    assert sess.processed_count == 6
    assert sess.total_input_tokens == 60


def test_one_failure_does_not_stop_batch(client, db, make_session, monkeypatch):
    async def fake(text, criteria):
        await asyncio.sleep(0.05)
        if text == "resume-2":
            raise RuntimeError("boom")
        return dict(RESULT), dict(USAGE)

    monkeypatch.setattr(batch_processor, "score_resume", fake)
    sid = _seed(db, make_session, 6)

    asyncio.run(batch_processor._process_session_async(sid))

    sess, cands = _load(sid)
    assert sess.processed_count == 5
    assert sess.status == "completed"
    assert cands["resume-2"].processed_at is None
