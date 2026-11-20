import asyncio

from app.models.candidate import Candidate
from app.services import batch_processor
from app.services.redact import redact_pii

SCORE = {"passed_dealbreakers": True, "rejection_reason": None, "final_score": 80,
         "one_liner": "ok", "category_scores": {}, "strengths": [], "concerns": [], "highlights": []}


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


def test_blind_session_scores_redacted_text(db, make_session, fake_llm):
    fake = fake_llm(lambda system, user: dict(SCORE))
    sid = make_session(db, status="processing", blind_mode=True, criteria_json="{}")
    db.add(Candidate(session_id=sid, filename="a.docx",
                     original_text="Jane Doe\njane.doe@x.com\nPython developer"))
    db.commit()
    asyncio.run(batch_processor._process_session_async(sid))
    db.expire_all()
    prompts = [c["user"] for c in fake.calls]
    assert any("[EMAIL]" in p for p in prompts)
    assert not any("jane.doe@x.com" in p for p in prompts)
    cand = db.query(Candidate).filter(Candidate.session_id == sid).one()
    assert "jane.doe@x.com" in cand.original_text
