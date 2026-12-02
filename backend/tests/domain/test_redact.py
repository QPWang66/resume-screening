import asyncio
import json

import pytest

from app.domain.redact import redact_pii
from app.models.candidate import Candidate
from app.services import batch_processor

SCORE = {
    "passed_dealbreakers": True,
    "rejection_reason": None,
    "final_score": 80,
    "one_liner": "ok",
    "category_scores": {},
    "strengths": [],
    "concerns": [],
    "highlights": [],
}


def test_redacts_contact():
    out = redact_pii("Jane Doe\njane.doe@x.com | +1 (416) 555-0199 | linkedin.com/in/janedoe")
    for bad in ("Jane", "Doe", "@", "555", "linkedin"):
        assert bad not in out
    for good in ("[NAME]", "[EMAIL]", "[PHONE]", "[LINK]"):
        assert good in out


def test_redact_keeps_skills():
    text = "Skills: C#, Node.js, ASP.NET, SQL 2019"
    assert redact_pii(text) == text
    assert redact_pii("Worked 2018-2022 on .NET") == "Worked 2018-2022 on .NET"


def test_heading_not_treated_as_name():
    text = "PROFESSIONAL SUMMARY 2024\nBuilt things."
    assert redact_pii(text) == text
    text = "PROFESSIONAL SUMMARY\nBuilt things."
    assert redact_pii(text) == text


def test_name_words_replaced_later_and_urls():
    out = redact_pii("Jane Doe\nJane built things. See https://x.io/jane and www.jane.dev\n0412345678")
    assert "Jane" not in out and "Doe" not in out
    assert out.count("[LINK]") == 2 and "[PHONE]" in out


def test_blind_session_scores_redacted_text(client, llm_registry, db, make_session, fake_llm):
    fake = fake_llm(lambda system, user: dict(SCORE))
    sid = make_session(db, status="processing", blind_mode=True, criteria_json="{}")
    db.add(
        Candidate(
            session_id=sid, filename="a.docx", original_text="Jane Doe\njane.doe@x.com\nPython developer"
        )
    )
    db.commit()
    asyncio.run(batch_processor._process_session_async(sid, llm_registry))
    db.expire_all()
    prompts = [c["user"] for c in fake.calls]
    assert any("[EMAIL]" in p for p in prompts)
    assert not any("jane.doe@x.com" in p for p in prompts)
    assert any("[NAME]" in p for p in prompts)
    assert not any("Jane" in p for p in prompts)
    cand = db.query(Candidate).filter(Candidate.session_id == sid).one()
    assert "jane.doe@x.com" in cand.original_text


@pytest.mark.parametrize(
    "text,gone",
    [
        ("JANE DOE\nToronto, ON | jane@x.com", ["JANE", "DOE", "jane"]),
        ("José García\nMadrid", ["José", "García"]),
        ("Zoë Smith", ["Zoë", "Smith"]),
        ("Jane Doe, P.Eng.\nCalgary", ["Jane", "Doe", "P.Eng"]),
        ("Dr. Jane Doe", ["Jane", "Doe"]),
        ("Jane van der Berg", ["Jane", "Berg"]),
        ("Curriculum Vitae\nJane Doe\nToronto", ["Jane", "Doe"]),
        ("Senior Software Engineer\nJane Doe", ["Jane", "Doe"]),
        ("Jane Doe\nJANE DOE built the API", ["Jane", "JANE", "Doe", "DOE"]),
    ],
)
def test_name_variants(text, gone):
    out = redact_pii(text)
    for g in gone:
        assert g not in out, out
    assert "[NAME]" in out


def test_name_heading_survives():
    assert "Curriculum Vitae" in redact_pii("Curriculum Vitae\nJane Doe\nToronto")
    assert "Senior Software Engineer" in redact_pii("Senior Software Engineer\nJane Doe")


@pytest.mark.parametrize("text", ["Started 2021-03-15", "2019.01-2021.03", "192.168.100.1"])
def test_dates_and_ips_not_phones(text):
    assert redact_pii(text) == text


@pytest.mark.parametrize("text", ["416.555.0199", "+1 (416) 555-0199"])
def test_real_phones(text):
    assert redact_pii(text) == "[PHONE]"


def test_blind_detail_evidence_uses_redacted_text(client, db, make_session):
    sid = make_session(db, blind_mode=True)
    c = Candidate(
        session_id=sid,
        filename="a.pdf",
        original_text="Jane Doe\nJane Doe led the migration of 40 services",
        category_scores_json=json.dumps(
            {"x": {"score": 80, "evidence": ["[NAME] led the migration of 40 services"]}}
        ),
    )
    db.add(c)
    db.commit()
    r = client.get(f"/api/screening/{sid}/candidate/{c.id}").json()
    assert r["unverified_evidence"] == []


def test_lowercase_prose_survives_common_word_names():
    assert "I will deliver" in redact_pii("Will Smith\nI will deliver")
    assert "professional with grace" in redact_pii("Grace Young\nYoung professional with grace")
    assert "Jane" not in redact_pii("JANE DOE\nJane led the team")
