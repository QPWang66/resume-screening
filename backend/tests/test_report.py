import json
from datetime import UTC, datetime

from app.models.candidate import Candidate


def _cand(sid, name, score, decision=None, qualified=True, **kw):
    return Candidate(
        session_id=sid,
        filename=name,
        final_score=score,
        decision=decision,
        passed_dealbreakers=qualified,
        one_liner="a liner",
        processed_at=datetime.now(UTC),
        **kw,
    )


def _get(client, sid):
    r = client.get(f"/api/screening/{sid}/report")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    return r.text


def test_report_lists_shortlisted_only(client, db, make_session):
    sid = make_session(db, title="Data Engineer", total_resumes=3, qualified_count=3)
    db.add_all(
        [
            _cand(
                sid,
                "alice.pdf",
                90,
                "shortlist",
                highlights_json=json.dumps(["h1", "h2", "h3", "h4"]),
                concerns_json=json.dumps(["c1", "c2", "c3", "c4"]),
                notes="strong",
                scored_model="anthropic:m1",
                scored_criteria_version=2,
            ),
            _cand(sid, "bravo.pdf", 80, "maybe"),
            _cand(sid, "charlie.docx", 70, None),
        ]
    )
    db.commit()
    html = _get(client, sid)
    assert "alice" in html and "bravo" not in html and "charlie" not in html
    assert "alice.pdf" not in html
    assert "h3" in html and "h4" not in html and "c3" in html and "c4" not in html
    assert "Data Engineer" in html and "strong" in html
    assert "3 resumes · 3 qualified · 1 shortlisted" in html
    assert "Scored by anthropic:m1 · criteria v2" in html
    assert "AI-assisted triage. Final decisions were made by a person." in html
    assert "@media print" in html and "No one is shortlisted yet" not in html


def test_report_fallback_top_n(client, db, make_session):
    sid = make_session(db, keep_count=2)
    db.add_all(
        [
            _cand(sid, "lima.pdf", 50),
            _cand(sid, "tango.pdf", 95),
            _cand(sid, "mike.pdf", 80),
            _cand(sid, "delta.pdf", 99, qualified=False),
        ]
    )
    db.commit()
    html = _get(client, sid)
    assert "No one is shortlisted yet, so this shows the top 2 qualified candidates by score." in html
    assert "tango" in html and "mike" in html and "lima" not in html and "delta" not in html
    assert html.index("tango") < html.index("mike")


def test_report_empty(client, db, make_session):
    sid = make_session(db)
    html = _get(client, sid)
    assert "No candidates to show yet." in html
    assert "Resume Screener" in html


def test_report_escapes_html(client, db, make_session):
    sid = make_session(db, title="<b>T</b>")
    db.add(
        _cand(
            sid,
            "x.pdf",
            90,
            "shortlist",
            notes="<script>alert(1)</script>",
            scored_model="<i>m</i>",
            scored_criteria_version=1,
        )
    )
    db.commit()
    html = _get(client, sid)
    assert "&lt;script&gt;" in html
    assert "<script" not in html
    assert "<b>T</b>" not in html and "<i>m</i>" not in html


def test_report_unknown_session_404(client):
    assert client.get("/api/screening/nope/report").status_code == 404


def test_report_keeps_note_line_breaks(client, db, make_session):
    sid = make_session(db, title="Analyst")
    db.add(_cand(sid, "dana.pdf", 88, "shortlist", notes="line one\nline two"))
    db.commit()
    html = _get(client, sid)
    assert "line one\nline two" in html
    assert ".notes{font-size:13px;margin-top:6px;white-space:pre-line}" in html
    assert html.count("Analyst") >= 2  # title computed once, used in <title> and <h1>
