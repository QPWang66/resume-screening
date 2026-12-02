import asyncio

from sqlmodel import Session

from app.config import settings
from app.db.engine import engine
from app.domain.models import ScoreResult
from app.domain.usage import TokenUsage
from app.models.candidate import Candidate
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


def _scored_session(db, make_session, monkeypatch, llm_registry, fake_llm):
    async def fake(provider, text, criteria):
        return RESULT, USAGE

    monkeypatch.setattr(batch_processor, "score_resume", fake)
    fake_llm(lambda s, u: {"summary": ""}, name="anthropic", model="test-model")
    sid = make_session(db, status="processing", criteria_version=3)
    db.add(Candidate(session_id=sid, filename="a.docx", original_text="resume-a"))
    db.commit()
    asyncio.run(batch_processor._process_session_async(sid, llm_registry))
    return sid


def test_stamp_saved_and_exported(client, llm_registry, fake_llm, db, make_session, monkeypatch):
    sid = _scored_session(db, make_session, monkeypatch, llm_registry, fake_llm)
    with Session(engine) as s:
        c = s.query(Candidate).filter(Candidate.session_id == sid).one()
        assert c.scored_model == "anthropic:test-model"
        assert c.scored_criteria_version == 3
        cid = c.id

    csv_text = client.get(f"/api/screening/{sid}/export").text
    assert "Scored By" in csv_text.splitlines()[0]
    assert "anthropic:test-model · criteria v3" in csv_text
    detail = client.get(f"/api/screening/{sid}/candidate/{cid}").json()
    assert detail["scored_model"] == "anthropic:test-model"
    assert detail["scored_criteria_version"] == 3


def test_pricing_null_when_unset(client, db, make_session, monkeypatch):
    monkeypatch.setattr(settings, "LLM_PRICE_INPUT_PER_MTOK", None)
    monkeypatch.setattr(settings, "LLM_PRICE_OUTPUT_PER_MTOK", 15.0)
    sid = make_session(db)
    assert client.get(f"/api/screening/{sid}/results").json()["session"]["pricing"] is None


def test_pricing_from_settings(client, db, make_session, monkeypatch):
    monkeypatch.setattr(settings, "LLM_PRICE_INPUT_PER_MTOK", 3.0)
    monkeypatch.setattr(settings, "LLM_PRICE_OUTPUT_PER_MTOK", 15.0)
    monkeypatch.setattr(settings, "LLM_PRICE_CACHE_WRITE_PER_MTOK", None)
    monkeypatch.setattr(settings, "LLM_PRICE_CACHE_READ_PER_MTOK", 0.3)
    sid = make_session(db)
    pricing = client.get(f"/api/screening/{sid}/results").json()["session"]["pricing"]
    assert pricing == {"input": 3.0, "output": 15.0, "cache_write": None, "cache_read": 0.3}
