import os
from datetime import datetime, timezone

from sqlmodel import select

from app.config import settings
from app.models.candidate import Candidate

# Extractor treats text under 50 chars as empty, so test resumes need some length
LONG = "Engineer with ten years of professional experience building backend services"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _upload(client, sid, files):
    r = client.post(f"/api/screening/{sid}/upload", files=[("files", (n, b, DOCX)) for n, b in files])
    assert r.status_code == 200, r.text
    return r.json()


def _cands(db, sid):
    db.expire_all()
    return db.exec(select(Candidate).where(Candidate.session_id == sid).order_by(Candidate.parsed_at)).all()


def test_same_name_files_both_kept(client, db, make_session, make_docx):
    sid = make_session(db)
    a, b = make_docx("Alice Smith\n" + LONG), make_docx("Bob Jones\n" + LONG)
    assert _upload(client, sid, [("cv.docx", a), ("cv.docx", b)])["uploaded_count"] == 2
    cands = _cands(db, sid)
    assert len(cands) == 2
    assert len({c.stored_filename for c in cands}) == 2
    served = set()
    for c in cands:
        r = client.get(f"/api/screening/{sid}/resume/{c.id}")
        assert r.status_code == 200
        assert "cv.docx" in r.headers["content-disposition"]
        served.add(r.content)
    assert served == {a, b}


def test_duplicate_flagged(client, db, make_session, make_docx):
    sid = make_session(db)
    data = make_docx("Alice Smith\n" + LONG)
    _upload(client, sid, [("one.docx", data)])
    _upload(client, sid, [("two.docx", data)])  # separate request
    _upload(client, sid, [("three.docx", data), ("four.docx", make_docx("Other Person\n" + LONG))])
    by_name = {c.filename: c for c in _cands(db, sid)}
    assert by_name["one.docx"].duplicate_of is None
    assert by_name["two.docx"].duplicate_of == by_name["one.docx"].id
    assert by_name["three.docx"].duplicate_of == by_name["one.docx"].id
    assert by_name["four.docx"].duplicate_of is None
    for c in by_name.values():
        c.processed_at = datetime.now(timezone.utc)
        db.add(c)
    db.commit()
    res = client.get(f"/api/screening/{sid}/results").json()
    flagged = {c["filename"]: c["duplicate_of"] for c in res["candidates"]}
    assert flagged["two.docx"] == by_name["one.docx"].id
    assert flagged["one.docx"] is None


def test_duplicate_within_one_request(client, db, make_session, make_docx):
    sid = make_session(db)
    data = make_docx("Same text\n" + LONG)
    _upload(client, sid, [("a.docx", data), ("b.docx", data)])
    by_name = {c.filename: c for c in _cands(db, sid)}
    assert by_name["b.docx"].duplicate_of == by_name["a.docx"].id


def test_fingerprint():
    from app.services.dedupe import text_fingerprint
    assert text_fingerprint("") is None and text_fingerprint("  \n ") is None
    assert text_fingerprint("Hello  World") == text_fingerprint("hello\nworld")


def test_legacy_row_still_served(client, db, make_session):
    sid = make_session(db)
    c = Candidate(session_id=sid, filename="old.pdf", original_text="x", stored_filename=None)
    db.add(c)
    db.commit()
    d = os.path.join(settings.UPLOAD_DIR, sid)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "old.pdf"), "wb") as f:
        f.write(b"%PDF-legacy")
    r = client.get(f"/api/screening/{sid}/resume/{c.id}")
    assert r.status_code == 200 and r.content == b"%PDF-legacy"
