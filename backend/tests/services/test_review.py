import asyncio
from datetime import UTC, datetime

import pytest
from sqlmodel import select

from app.core.config import Settings
from app.db.tables import Candidate, CriteriaConversation, Job, ScreeningSession
from app.domain.enums import Decision
from app.domain.errors import Conflict, LLMBadOutput, NotFound
from app.services.export import results_csv
from app.services.interview import InterviewService
from app.services.review import ReviewService
from app.services.schemas import ReviewUpdate

SETTINGS = Settings(_env_file=None, LLM_PRICE_INPUT_PER_MTOK=3.0, LLM_PRICE_OUTPUT_PER_MTOK=15.0)


def _scored(sid, name, score, **kw):
    kw.setdefault("passed_dealbreakers", True)
    return Candidate(session_id=sid, filename=name, final_score=score, processed_at=datetime.now(UTC), **kw)


def test_list_sessions_counts_shortlisted(db, make_session):
    sid = make_session(db, title="Data Engineer")
    db.add_all([_scored(sid, "a.pdf", 90, decision=Decision.SHORTLIST), _scored(sid, "b.pdf", 80)])
    db.commit()
    mine = next(s for s in ReviewService(db, SETTINGS).list_sessions() if s.id == sid)
    assert (mine.title, mine.shortlisted_count, mine.status) == ("Data Engineer", 1, "draft")


def test_get_session_and_not_found(db, make_session):
    sid = make_session(db, job_description="We are hiring a Data Engineer to build pipelines")
    detail = ReviewService(db, SETTINGS).get_session(sid)
    assert detail.title == "Data Engineer" and detail.blind_mode is False
    with pytest.raises(NotFound):
        ReviewService(db, SETTINGS).get_session("nope")


def test_delete_session_removes_rows_and_uploads(db, make_session, tmp_path):
    sid = make_session(db)
    db.add_all(
        [
            Candidate(session_id=sid, filename="a.pdf"),
            CriteriaConversation(session_id=sid, role="user", message="hi"),
            Job(session_id=sid),
        ]
    )
    db.commit()
    (tmp_path / sid).mkdir()
    (tmp_path / sid / "a.pdf").write_bytes(b"%PDF")

    ReviewService(db, SETTINGS).delete_session(sid, tmp_path)

    assert db.get(ScreeningSession, sid) is None
    for model in (Candidate, CriteriaConversation, Job):
        assert db.exec(select(model).where(model.session_id == sid)).all() == []
    assert not (tmp_path / sid).exists()


def test_results_ranks_and_keeps_both_row_shapes(db, make_session):
    sid = make_session(db, insights={"summary": "ok"})
    db.add_all(
        [
            _scored(sid, "low.pdf", 60),
            _scored(sid, "high.pdf", 90),
            _scored(sid, "rejected.pdf", 95, passed_dealbreakers=False),
            Candidate(session_id=sid, filename="scan.pdf", extraction_warning="OCR failed"),
            Candidate(session_id=sid, filename="pending.pdf", original_text="x"),  # not shown yet
        ]
    )
    db.commit()
    view = ReviewService(db, SETTINGS).results(sid)
    assert [c.filename for c in view.candidates] == ["high.pdf", "low.pdf", "rejected.pdf", "scan.pdf"]
    assert view.session.skipped_count == 1
    assert view.session.pricing is not None and view.session.pricing.input == 3.0
    assert view.insights == {"summary": "ok"}

    rows = view.model_dump()["candidates"]
    assert "skipped" not in rows[0] and rows[0]["decision"] is None
    assert rows[3]["skipped"] is True and "decision" not in rows[3]


def test_candidate_detail_and_review_update(db, make_session):
    sid = make_session(db)
    c = _scored(sid, "a.pdf", 70, original_text="Built APIs")
    db.add(c)
    db.commit()
    svc = ReviewService(db, SETTINGS)
    assert svc.candidate_detail(sid, c.id).original_text == "Built APIs"

    state = svc.update_review(sid, c.id, ReviewUpdate(decision=Decision.MAYBE, notes="call"))
    assert (state.decision, state.notes) == ("maybe", "call")
    state = svc.update_review(sid, c.id, ReviewUpdate.model_validate({"notes": "called"}))
    assert (state.decision, state.notes) == ("maybe", "called")  # unsent fields are untouched
    state = svc.update_review(sid, c.id, ReviewUpdate.model_validate({"decision": None}))
    assert state.decision is None

    other = make_session(db)
    with pytest.raises(NotFound):
        svc.candidate_detail(other, c.id)


def test_results_csv_ranks_and_marks_skipped(db, make_session):
    sid = make_session(db)
    rows = [
        _scored(
            sid, "a.pdf", 90, decision=Decision.SHORTLIST, scored_model="fake:m", scored_criteria_version=2
        ),
        _scored(sid, "b.pdf", 50, passed_dealbreakers=False, notes="no"),
        Candidate(session_id=sid, filename="scan.pdf", extraction_warning="OCR failed"),
        Candidate(session_id=sid, filename="new.pdf", original_text="x"),
    ]
    lines = results_csv(rows).splitlines()
    assert lines[0] == "Rank,Filename,Score,Status,Decision,Notes,One Liner,Rejection Reason,Scored By"
    assert lines[1:] == [
        "1,a.pdf,90,Qualified,Shortlist,,,,fake:m · criteria v2",
        "2,b.pdf,50,Rejected,,no,,,",
        "-,scan.pdf,-,Skipped,,,,,",
        "3,new.pdf,-,Pending,,,,,",
    ]


def test_interview_for_unscored_candidate_is_conflict(db, make_session, llm_registry, fake_llm):
    fake = fake_llm([])
    sid = make_session(db)
    c = Candidate(session_id=sid, filename="a.pdf", original_text="x")
    db.add(c)
    db.commit()
    with pytest.raises(Conflict, match="Candidate has not been scored yet"):
        asyncio.run(InterviewService(db, llm_registry).suggest(sid, c.id))
    assert fake.calls == []


def test_interview_empty_reply_is_bad_output_but_usage_is_recorded(db, make_session, llm_registry, fake_llm):
    fake_llm([{"questions": []}])
    sid = make_session(db)
    c = _scored(sid, "a.pdf", 70, original_text="Built APIs")
    db.add(c)
    db.commit()
    with pytest.raises(LLMBadOutput):
        asyncio.run(InterviewService(db, llm_registry).suggest(sid, c.id))
    db.expire_all()
    assert db.get(ScreeningSession, sid).total_input_tokens == 10
    assert db.get(Candidate, c.id).interview_questions is None
