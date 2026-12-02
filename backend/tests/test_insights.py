import asyncio

from sqlmodel import Session

from app.db.engine import engine
from app.domain.models import ScoreResult
from app.domain.usage import TokenUsage
from app.models.candidate import Candidate
from app.models.session import ScreeningSession
from app.services import batch_processor

RESULT = {
    "passed_dealbreakers": True,
    "rejection_reason": None,
    "final_score": 80,
    "one_liner": "solid backend dev",
    "category_scores": {},
    "strengths": [],
    "concerns": ["no cloud experience"],
    "highlights": [],
}
INSIGHTS = {"summary": "Strong pool overall.", "common_gaps": ["cloud"], "standouts": ["solid backend dev"]}
SECRET = "SECRET-RESUME-BODY"


def _seed(db, make_session, n=3):
    sid = make_session(db, status="processing")
    for i in range(1, n + 1):
        db.add(Candidate(session_id=sid, filename=f"name{i}.docx", original_text=f"{SECRET} {i}"))
    db.commit()
    return sid


def _patch_scoring(monkeypatch):
    async def fake(provider, text, criteria):
        return ScoreResult.model_validate(RESULT), TokenUsage(10, 5)

    monkeypatch.setattr(batch_processor, "score_resume", fake)


def _session(sid):
    with Session(engine) as s:
        sess = s.get(ScreeningSession, sid)
        s.expunge_all()
        return sess


def test_insights_saved(client, llm_registry, db, make_session, monkeypatch, fake_llm):
    _patch_scoring(monkeypatch)
    fake_llm(lambda system, user: dict(INSIGHTS))
    sid = _seed(db, make_session)
    asyncio.run(batch_processor._process_session_async(sid, llm_registry))

    results = client.get(f"/api/screening/{sid}/results").json()
    assert results["insights"]["summary"]
    assert results["insights"]["common_gaps"] == ["cloud"]
    sess = _session(sid)
    assert sess.total_input_tokens == 3 * 10 + 10  # insights usage included


def test_insights_failure_is_non_fatal(client, llm_registry, db, make_session, monkeypatch, fake_llm, caplog):
    _patch_scoring(monkeypatch)

    def boom(system, user):
        raise RuntimeError("llm down: RAW-MODEL-OUTPUT")

    fake = fake_llm(boom)
    sid = _seed(db, make_session)
    with caplog.at_level("ERROR"):
        asyncio.run(batch_processor._process_session_async(sid, llm_registry))

    assert len(fake.calls) == 1
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "Pool insights failed" in logged and "RuntimeError" in logged
    assert SECRET not in logged and "RAW-MODEL-OUTPUT" not in logged

    assert _session(sid).status == "completed"
    assert client.get(f"/api/screening/{sid}/results").json()["insights"] == {}


def test_insights_malformed_reply_is_normalised(
    client, llm_registry, db, make_session, monkeypatch, fake_llm
):
    _patch_scoring(monkeypatch)
    fake_llm(lambda s, u: {"summary": "ok", "common_gaps": "nope"})
    sid = _seed(db, make_session)
    asyncio.run(batch_processor._process_session_async(sid, llm_registry))
    ins = client.get(f"/api/screening/{sid}/results").json()["insights"]
    assert ins == {"summary": "ok", "common_gaps": [], "standouts": []}


def test_insights_payload_has_no_resume_text(client, llm_registry, db, make_session, monkeypatch, fake_llm):
    _patch_scoring(monkeypatch)
    fake = fake_llm(lambda system, user: dict(INSIGHTS))
    sid = _seed(db, make_session)
    asyncio.run(batch_processor._process_session_async(sid, llm_registry))

    assert len(fake.calls) == 1
    prompt = fake.calls[0]["system"] + fake.calls[0]["user"]
    assert SECRET not in prompt
    assert "name1.docx" not in prompt
    assert "no cloud experience" in prompt


def test_no_scored_candidates_skips_insights(client, llm_registry, db, make_session, monkeypatch, fake_llm):
    async def fail(provider, text, criteria):
        raise RuntimeError("x")

    monkeypatch.setattr(batch_processor, "score_resume", fail)
    fake = fake_llm(lambda s, u: dict(INSIGHTS))
    sid = _seed(db, make_session, 2)
    asyncio.run(batch_processor._process_session_async(sid, llm_registry))
    assert len(fake.calls) == 0
    assert _session(sid).status == "completed"


def test_batch_without_insights_patch_still_completes(client, llm_registry, db, make_session, monkeypatch):
    _patch_scoring(monkeypatch)  # insights hits the suite-wide LLM guard and fails harmlessly
    sid = _seed(db, make_session)
    asyncio.run(batch_processor._process_session_async(sid, llm_registry))
    assert _session(sid).status == "completed"
    assert client.get(f"/api/screening/{sid}/results").json()["insights"] == {}
