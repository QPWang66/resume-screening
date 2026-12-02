import json

import pytest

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
        category_scores_json=json.dumps(
            {
                "sql": {"score": 70, "evidence": ["Built SQL dashboards", "Led a team of 40 engineers"]},
            }
        ),
    )
    db.add(c)
    db.commit()
    r = client.get(f"/api/screening/{sid}/candidate/{c.id}")
    assert r.status_code == 200
    assert r.json()["unverified_evidence"] == ["Led a team of 40 engineers"]


RESUME = "Led migration of billing to AWS in 2021.\n\u2022 Reduced costs by 30 percent across teams\nManaged vendor contracts for the region"


def test_ellipsis_quote_with_all_fragments_present():
    for sep in ("...", "\u2026"):
        q = f"Led migration of billing to AWS{sep}Reduced costs by 30 percent"
        assert unverified_quotes(RESUME, {"a": {"evidence": [q]}}) == []


def test_ellipsis_quote_with_missing_fragment_is_flagged():
    q = "Led migration of billing to AWS ... Built a Kubernetes platform"
    assert unverified_quotes(RESUME, {"a": {"evidence": [q]}}) == [q]


def test_absence_statements_are_not_flagged():
    for q in (
        "No explicit evidence of Kubernetes",
        "Not mentioned in the resume at all",
        "None found for this criterion",
        "N/A for this requirement here",
        "Kubernetes experience is not specified anywhere",
    ):
        assert unverified_quotes(RESUME, {"a": {"evidence": [q]}}) == [], q


def test_quote_across_bullet_glyph_is_not_flagged():
    q = "Led migration of billing to AWS in 2021. Reduced costs by 30 percent"
    assert unverified_quotes(RESUME, {"a": {"evidence": [q]}}) == []
    q2 = "\u25aa Managed vendor contracts for the region"
    assert unverified_quotes(RESUME, {"a": {"evidence": [q2]}}) == []


@pytest.mark.parametrize(
    "quote,resume",
    [
        ("two-tower neural network, utilizing", "Built a two-tower neural network , utilizing embeddings"),
        ("training speed by 120%", "Improved training speed by 120 % on GPUs"),
        ("Long Short-Term Memory", "Used Long Short-T erm Memory models"),
        ("React-based front end, FastAPI backend, and", "A React-based front end, F astAPIbackend, and a DB"),
        ("Courses: Machine Learning", "Courses : Machine Learning, Statistics"),
        ("integrating multi-modal data sources", "Worked on integrating\nmulti-modal data sources daily"),
    ],
)
def test_pdf_spacing_artefacts_are_not_flagged(quote, resume):
    assert unverified_quotes(resume, {"a": {"evidence": [quote]}}) == []
