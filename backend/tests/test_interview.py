from datetime import UTC, datetime

from app.db.tables import Candidate, ScreeningSession

QS = [{"question": f"Question {i}?", "why": f"reason {i}"} for i in range(1, 6)]


def _seed(db, make_session, scored=True):
    sid = make_session(db, criteria={"must_have": ["python"]})
    c = Candidate(
        session_id=sid,
        filename="a.docx",
        original_text="Built APIs in Python.",
        concerns=["no cloud experience"],
        category_scores={"skills": {"score": 80, "evidence": "Led a team of 40 engineers"}},
        processed_at=datetime.now(UTC) if scored else None,
    )
    db.add(c)
    db.commit()
    return sid, c.id


def _url(sid, cid):
    return f"/api/screening/{sid}/candidate/{cid}/interview-questions"


def test_generates_stores_and_returns(client, db, make_session, fake_llm):
    sid, cid = _seed(db, make_session)
    fake = fake_llm([{"questions": [*QS, {"question": "6th?", "why": ""}]}])
    r = client.post(_url(sid, cid))
    assert r.status_code == 200
    assert r.json()["questions"] == QS
    detail = client.get(f"/api/screening/{sid}/candidate/{cid}").json()
    assert detail["interview_questions"] == QS
    db.expire_all()
    s = db.get(ScreeningSession, sid)
    assert s.total_input_tokens == 10 and s.total_output_tokens == 5
    system, user = fake.calls[0]["system"], fake.calls[0]["user"]
    assert "protected characteristics" in system and "marital status" in system
    assert "no cloud experience" in user and "Led a team of 40 engineers" in user


def test_unscored_409(client, db, make_session, fake_llm):
    sid, cid = _seed(db, make_session, scored=False)
    fake_llm([])
    r = client.post(_url(sid, cid))
    assert r.status_code == 409
    assert r.json()["detail"] == "Candidate has not been scored yet"


def test_unknown_or_wrong_session_404(client, db, make_session, fake_llm):
    sid, cid = _seed(db, make_session)
    other = make_session(db)
    fake_llm([])
    assert client.post(_url(sid, "nope")).status_code == 404
    assert client.post(_url(other, cid)).status_code == 404


def test_unusable_reply_502_stores_nothing(client, db, make_session, fake_llm):
    sid, cid = _seed(db, make_session)
    fake_llm([{"questions": ["bare string", {"question": "  "}, {"why": "x"}]}])
    r = client.post(_url(sid, cid))
    assert r.status_code == 502
    assert r.json()["detail"] == "The AI did not return usable questions. Try again."
    assert client.get(f"/api/screening/{sid}/candidate/{cid}").json()["interview_questions"] is None


def test_llm_failure_is_logged_by_type_without_a_traceback(client, db, make_session, fake_llm, caplog):
    from app.domain.errors import LLMUnavailable

    sid, cid = _seed(db, make_session)

    def down(system, user):
        raise LLMUnavailable("down")

    fake_llm(down)
    with caplog.at_level("ERROR"):
        assert client.post(_url(sid, cid)).status_code == 502
    [record] = [r for r in caplog.records if r.name == "app.services.interview"]
    assert record.getMessage() == "Interview question generation failed: LLMUnavailable"
    assert record.exc_info is None


def test_tokens_added_during_the_call_are_kept(client, db, engine, make_session, fake_llm):
    from sqlmodel import Session

    sid, cid = _seed(db, make_session)

    def scoring_adds_tokens_meanwhile(system, user):
        with Session(engine) as other:
            s = other.get(ScreeningSession, sid)
            s.total_input_tokens, s.total_output_tokens = 1000, 500
            other.add(s)
            other.commit()
        return {"questions": QS}

    fake_llm(scoring_adds_tokens_meanwhile)
    assert client.post(_url(sid, cid)).status_code == 200
    db.expire_all()
    s = db.get(ScreeningSession, sid)
    assert (s.total_input_tokens, s.total_output_tokens) == (1010, 505)
