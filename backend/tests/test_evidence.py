import json

from app.models.candidate import Candidate
from app.services.evidence import unverified_quotes


def test_flags_invented_quote():
    scores = {"sql": {"score": 70, "evidence": ["Led a team of 40"]}}
    assert unverified_quotes("Built SQL dashboards", scores) == ["Led a team of 40"]


def test_quote_normalisation():
    resume = "Built \u201cML\u201d pipe-\nlines  for finance"
    scores = {"ml": {"score": 80, "evidence": ['Built "ML" pipelines for finance']}}
    assert unverified_quotes(resume, scores) == []


def test_handles_missing():
    assert unverified_quotes("text", None) == []
    assert unverified_quotes("text", {}) == []
    assert unverified_quotes("", {"a": {"evidence": ["Led a team of 40 people"]}}) == []
    assert unverified_quotes(None, {"a": {"evidence": ["Led a team of 40 people"]}}) == []


def test_string_evidence_short_and_junk():
    scores = {
        "a": {"evidence": "Led a team of 40 engineers"},
        "b": {"evidence": ["short", 5, None]},
        "c": "not a dict",
    }
    assert unverified_quotes("Built SQL dashboards", scores) == ["Led a team of 40 engineers"]


def test_api_returns_unverified(client, db, make_session):
    sid = make_session(db)
    c = Candidate(
        session_id=sid,
        filename="a.pdf",
        original_text="Built SQL dashboards for the finance team",
        category_scores_json=json.dumps({
            "sql": {"score": 70, "evidence": ["Built SQL dashboards", "Led a team of 40 engineers"]},
        }),
    )
    db.add(c)
    db.commit()
    r = client.get(f"/api/screening/{sid}/candidate/{c.id}")
    assert r.status_code == 200
    assert r.json()["unverified_evidence"] == ["Led a team of 40 engineers"]
