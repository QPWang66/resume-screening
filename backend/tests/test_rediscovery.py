from sqlmodel import select

from app.db.tables import Candidate, ScreeningSession

LONG = "Engineer with ten years of professional experience building backend services"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _upload(client, sid, files):
    r = client.post(f"/api/screening/{sid}/upload", files=[("files", (n, b, DOCX)) for n, b in files])
    assert r.status_code == 200, r.text


def test_import_past_applicants(client, db, make_session, make_docx):
    for old in db.exec(select(Candidate)).all():  # DB is shared across tests; start clean
        db.delete(old)
    db.commit()
    a, a2 = make_docx("Alice Smith\n" + LONG), make_docx("Bob Jones\n" + LONG)
    b = make_docx("Carol White\n" + LONG)
    sa, sb, sc, sd = (make_session(db) for _ in range(4))
    _upload(client, sa, [("a.docx", a), ("a2.docx", a2)])
    _upload(client, sb, [("b.docx", b)])
    _upload(client, sc, [("same_as_a.docx", a)])

    r = client.post(f"/api/screening/{sd}/import-past")
    assert r.status_code == 200, r.text
    assert r.json() == {"imported": 3, "skipped_duplicates": 1}

    db.expire_all()
    assert db.get(ScreeningSession, sd).total_resumes == 3
    cands = db.exec(select(Candidate).where(Candidate.session_id == sd)).all()
    assert len(cands) == 3
    for c in cands:
        assert c.imported_from_session in (sa, sb, sc)
        assert c.text_hash and c.final_score is None and c.decision is None
        assert client.get(f"/api/screening/{sd}/resume/{c.id}").status_code == 200

    assert client.post(f"/api/screening/{sd}/import-past").json()["imported"] == 0
    res = client.get(f"/api/screening/{sd}/results").json()
    assert "imported_from_session" in res["candidates"][0] if res.get("candidates") else True


def test_import_past_unknown_session(client):
    assert client.post("/api/screening/nope/import-past").status_code == 404


def test_import_past_drops_scoring_failure_warning(client, db, make_session):
    from app.domain.warnings import SCORING_FAILED_WARNING

    for old in db.exec(select(Candidate)).all():
        db.delete(old)
    db.commit()
    src, dst = make_session(db), make_session(db)
    db.add(
        Candidate(
            session_id=src,
            filename="a.pdf",
            original_text=LONG,
            extraction_warning=f"OCR used {SCORING_FAILED_WARNING}",
        )
    )
    db.commit()

    assert client.post(f"/api/screening/{dst}/import-past").json()["imported"] == 1
    db.expire_all()
    new = db.exec(select(Candidate).where(Candidate.session_id == dst)).one()
    assert new.extraction_warning == "OCR used"


def test_adding_resumes_while_screening_runs_is_409(client, db, make_session, make_docx):
    sid = make_session(db, status="processing")
    r = client.post(f"/api/screening/{sid}/upload", files=[("files", ("a.docx", make_docx(LONG), DOCX))])
    assert r.status_code == 409
    assert r.json()["detail"] == "Cannot add resumes while screening is running"
    assert client.post(f"/api/screening/{sid}/import-past").status_code == 409
