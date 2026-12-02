from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import select

from app.db.tables import Candidate, CriteriaConversation, Job, ScreeningSession
from app.domain.errors import NotFound
from app.domain.warnings import SCORING_FAILED_WARNING
from app.repositories.candidates import CandidateRepository
from app.repositories.jobs import JobRepository
from app.repositories.sessions import SessionRepository

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def _c(sid, name, minutes=0, **kw):
    return Candidate(session_id=sid, filename=name, parsed_at=T0 + timedelta(minutes=minutes), **kw)


def test_list_ranked_orders_passed_then_score_with_nulls_last(rdb, sess):
    rows = [
        _c(sess.id, "unscored", 0),
        _c(sess.id, "failed-high", 1, passed_dealbreakers=False, final_score=99),
        _c(sess.id, "pass-low", 2, passed_dealbreakers=True, final_score=50),
        _c(sess.id, "pass-high", 3, passed_dealbreakers=True, final_score=80),
        _c(sess.id, "pass-null", 4, passed_dealbreakers=True),
        _c(sess.id, "failed-low", 5, passed_dealbreakers=False, final_score=10),
    ]
    rdb.add_all(rows)
    rdb.commit()
    names = [c.filename for c in CandidateRepository(rdb).list_ranked(sess.id)]
    assert names == [
        "pass-high",
        "pass-low",
        "pass-null",
        "failed-high",
        "failed-low",
        "unscored",
    ]


def test_list_ranked_ties_break_by_parsed_at(rdb, sess):
    rdb.add_all(
        [
            _c(sess.id, "later", 5, passed_dealbreakers=True, final_score=70),
            _c(sess.id, "earlier", 1, passed_dealbreakers=True, final_score=70),
        ]
    )
    rdb.commit()
    names = [c.filename for c in CandidateRepository(rdb).list_ranked(sess.id)]
    assert names == ["earlier", "later"]


def test_get_in_session_and_count(rdb, sess):
    other = ScreeningSession(job_description="x", keep_count=1)
    rdb.add(other)
    c = _c(sess.id, "a")
    rdb.add(c)
    rdb.commit()
    repo = CandidateRepository(rdb)
    assert repo.get_in_session(sess.id, c.id).id == c.id
    with pytest.raises(NotFound, match="Candidate not found"):
        repo.get_in_session(other.id, c.id)
    assert repo.count(sess.id) == 1
    assert repo.count(other.id) == 0
    assert [x.id for x in repo.list_for_session(sess.id)] == [c.id]


def test_text_hashes_first_by_parsed_at_skips_null(rdb, sess):
    first = _c(sess.id, "a", 1, text_hash="h1")
    dup = _c(sess.id, "b", 2, text_hash="h1")
    nohash = _c(sess.id, "c", 3)
    rdb.add_all([dup, first, nohash])
    rdb.commit()
    assert CandidateRepository(rdb).text_hashes(sess.id) == {"h1": first.id}


def test_importable_excludes_session_and_missing_text(rdb, sess):
    other = ScreeningSession(job_description="x", keep_count=1)
    rdb.add(other)
    rdb.commit()
    keep2 = _c(other.id, "k2", 2, original_text="t")
    keep1 = _c(other.id, "k1", 1, original_text="t")
    rdb.add_all([keep2, keep1, _c(other.id, "notext", 0), _c(sess.id, "mine", 0, original_text="t")])
    rdb.commit()
    got = CandidateRepository(rdb).importable(sess.id)
    assert [c.filename for c in got] == ["k1", "k2"]


def test_reset_scores_clears_scoring_fields_only(rdb, sess):
    c = _c(
        sess.id,
        "a",
        passed_dealbreakers=True,
        final_score=80,
        rejection_reason="r",
        one_liner="o",
        category_scores={"x": 1},
        strengths=["s"],
        concerns=["c"],
        highlights=["h"],
        interview_questions=[{"q": 1}],
        processed_at=T0,
        scored_model="p:m",
        scored_criteria_version=2,
        extraction_warning=f"OCR used. {SCORING_FAILED_WARNING}",
        decision="shortlist",
        notes="keep me",
    )
    rdb.add(c)
    rdb.commit()
    CandidateRepository(rdb).reset_scores(sess.id)
    rdb.commit()
    rdb.refresh(c)
    assert c.passed_dealbreakers is None and c.final_score is None
    assert c.category_scores is None and c.interview_questions is None
    assert c.processed_at is None and c.scored_model is None
    assert c.extraction_warning == "OCR used."
    assert c.notes == "keep me" and c.decision == "shortlist"


def test_session_repository(rdb, sess):
    repo = SessionRepository(rdb)
    with pytest.raises(NotFound, match="Session not found"):
        repo.get("nope")
    assert repo.get(sess.id).id == sess.id

    newer = ScreeningSession(job_description="n", keep_count=1, created_at=T0 + timedelta(days=400))
    repo.add(newer)
    rdb.add(_c(sess.id, "a", decision="shortlist"))
    rdb.add(_c(sess.id, "b", decision="maybe"))
    rdb.commit()
    listing = repo.list_with_shortlist_counts()
    assert [(s.id, n) for s, n in listing] == [(newer.id, 0), (sess.id, 1)]

    repo.add_turn(sess.id, "user", "hi")
    repo.add_turn(sess.id, "assistant", "hello")
    rdb.commit()
    assert [t.message for t in repo.conversation(sess.id)] == ["hi", "hello"]


def test_delete_cascade_removes_children(rdb, sess):
    repo = SessionRepository(rdb)
    repo.add_turn(sess.id, "user", "hi")
    rdb.add(_c(sess.id, "a"))
    JobRepository(rdb).enqueue(sess.id)
    rdb.commit()
    repo.delete_cascade(sess.id)
    rdb.commit()
    for model in (Candidate, CriteriaConversation, Job, ScreeningSession):
        assert rdb.exec(select(model)).first() is None
    with pytest.raises(NotFound):
        repo.delete_cascade(sess.id)
