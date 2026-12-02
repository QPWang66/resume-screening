import asyncio

import pytest
from sqlalchemy import func
from sqlmodel import Session, select

from app.db.tables import CriteriaConversation, ScreeningSession
from app.domain.enums import SessionStatus
from app.domain.errors import Conflict, LLMUnavailable
from app.services.criteria import CriteriaService
from app.services.schemas import SessionCreate

DRAFT = {"human_readable": "Must know Python.", "structured": {"must_have": ["python"]}}
REFINED = {
    "human_readable": "Must know Python and SQL.",
    "structured": {"must_have": ["python", "sql"]},
    "changes_made": "Added SQL",
}


def _count_sessions(db) -> int:
    return db.exec(select(func.count()).select_from(ScreeningSession)).one()


def test_start_persists_session_with_draft_criteria(db, llm_registry, fake_llm):
    fake_llm([DRAFT])
    req = SessionCreate(job_description="Backend developer", keep_count=5, hr_notes="remote ok")
    s = asyncio.run(CriteriaService(db, llm_registry).start(req))
    db.expire_all()
    stored = db.get(ScreeningSession, s.id)
    assert stored.status == SessionStatus.DRAFT
    assert stored.criteria == {"must_have": ["python"]}
    assert (stored.total_input_tokens, stored.total_output_tokens) == (10, 5)


def test_start_persists_nothing_when_llm_fails(db, llm_registry, fake_llm):
    def unavailable(system, user):
        raise LLMUnavailable("down")

    fake_llm(unavailable)
    before = _count_sessions(db)
    with pytest.raises(LLMUnavailable):
        asyncio.run(CriteriaService(db, llm_registry).start(SessionCreate(job_description="x", keep_count=5)))
    db.rollback()
    assert _count_sessions(db) == before


def test_refine_while_processing_is_conflict(db, make_session, llm_registry, fake_llm):
    fake = fake_llm([])
    sid = make_session(db, status=SessionStatus.PROCESSING, criteria_human_readable="x")
    with pytest.raises(Conflict):
        asyncio.run(CriteriaService(db, llm_registry).refine(sid, "Add SQL"))
    assert fake.calls == []  # rejected before spending tokens


def test_refine_after_completed_marks_criteria_updated_and_bumps_version(
    db, make_session, llm_registry, fake_llm
):
    fake = fake_llm([REFINED])
    sid = make_session(
        db, status=SessionStatus.COMPLETED, criteria_human_readable="Must know Python.", criteria={"a": 1}
    )
    s, changes = asyncio.run(CriteriaService(db, llm_registry).refine(sid, "Add SQL"))
    assert changes == "Added SQL" and s.criteria_version == 2
    db.expire_all()
    stored = db.get(ScreeningSession, sid)
    assert stored.status == SessionStatus.CRITERIA_UPDATED
    assert stored.criteria_version == 2
    assert stored.criteria == {"must_have": ["python", "sql"]}
    turns = db.exec(select(CriteriaConversation).where(CriteriaConversation.session_id == sid)).all()
    assert [(t.role, t.message) for t in turns] == [("user", "Add SQL")]
    assert "CURRENT REQUEST: Add SQL" in fake.calls[0]["user"]


def test_refine_draft_keeps_status_and_logs_pasted_criteria_generically(
    db, make_session, llm_registry, fake_llm
):
    fake = fake_llm([REFINED])
    sid = make_session(db, criteria_human_readable="old")
    asyncio.run(CriteriaService(db, llm_registry).refine(sid, "1. Python\n2. SQL", pasted=True))
    db.expire_all()
    assert db.get(ScreeningSession, sid).status == SessionStatus.DRAFT
    turns = db.exec(select(CriteriaConversation).where(CriteriaConversation.session_id == sid)).all()
    assert [t.message for t in turns] == ["Paste criteria"]
    assert "CURRENT REQUEST: 1. Python\n2. SQL" in fake.calls[0]["user"]


def test_refine_does_not_change_criteria_a_run_started_meanwhile(
    db, engine, make_session, llm_registry, fake_llm
):
    sid = make_session(db, status=SessionStatus.COMPLETED, criteria_human_readable="old", criteria={"a": 1})

    def run_starts_while_model_answers(system, user):
        with Session(engine) as other:  # the user pressed Re-run during the call
            s = other.get(ScreeningSession, sid)
            s.status, s.total_input_tokens = SessionStatus.QUEUED, 1000
            other.add(s)
            other.commit()
        return REFINED

    fake_llm(run_starts_while_model_answers)
    with pytest.raises(Conflict):
        asyncio.run(CriteriaService(db, llm_registry).refine(sid, "Add SQL"))
    db.expire_all()
    stored = db.get(ScreeningSession, sid)
    assert (stored.status, stored.criteria, stored.criteria_version) == (SessionStatus.QUEUED, {"a": 1}, 1)
    assert stored.total_input_tokens == 1010  # the run's write kept, this call's tokens added
    assert db.exec(select(CriteriaConversation).where(CriteriaConversation.session_id == sid)).all() == []
