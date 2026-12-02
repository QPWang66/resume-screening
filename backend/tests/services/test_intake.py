import pytest
from sqlmodel import select

from app.db.tables import Candidate, ScreeningSession
from app.domain.enums import SessionStatus
from app.domain.errors import Conflict, NotFound
from app.services.intake import IncomingFile, IntakeService

LONG = "Engineer with ten years of professional experience building backend services"


def _cands(db, sid):
    db.expire_all()
    return db.exec(select(Candidate).where(Candidate.session_id == sid).order_by(Candidate.parsed_at)).all()


def test_upload_stores_files_and_marks_duplicates(db, make_session, make_docx, tmp_path):
    sid = make_session(db)
    a = make_docx("Alice Smith\n" + LONG)
    svc = IntakeService(db, tmp_path, max_upload_mb=1)
    first = svc.upload(sid, [IncomingFile("../../a.docx", a)])
    second = svc.upload(sid, [IncomingFile("copy.docx", a), IncomingFile("again.docx", a)])
    assert (first.uploaded_count, second.uploaded_count) == (1, 2)

    original, copy, again = _cands(db, sid)
    assert original.filename == "a.docx"  # directory parts stripped
    assert original.duplicate_of is None
    assert copy.duplicate_of == original.id and again.duplicate_of == original.id
    for c in (original, copy, again):
        assert c.stored_filename == f"{c.id}.docx"
        assert (tmp_path / sid / c.stored_filename).read_bytes() == a
    assert db.get(ScreeningSession, sid).total_resumes == 3


def test_upload_rejects_fake_pdf_and_oversize(db, make_session, tmp_path):
    sid = make_session(db)
    big = b"%PDF" + b"0" * (1024 * 1024)
    report = IntakeService(db, tmp_path, max_upload_mb=1).upload(
        sid,
        [
            IncomingFile("fake.pdf", b"hello"),
            IncomingFile("big.pdf", big),
            IncomingFile("fake.docx", b"not a zip"),
            IncomingFile("evil.exe", b"MZ"),
        ],
    )
    assert report.uploaded_count == 0
    assert [(f.filename, f.error) for f in report.failed_files] == [
        ("fake.pdf", "Not a valid PDF"),
        ("big.pdf", "File exceeds 1 MB"),
        ("fake.docx", "Not a valid Word document"),
        ("evil.exe", "Only PDF and Word (.docx) files are accepted"),
    ]
    assert _cands(db, sid) == []
    assert db.get(ScreeningSession, sid).total_resumes == 0


def test_upload_reports_extraction_warnings(db, make_session, make_docx, tmp_path):
    sid = make_session(db)
    report = IntakeService(db, tmp_path, max_upload_mb=1).upload(
        sid, [IncomingFile("short.docx", make_docx("too short"))]
    )
    assert report.uploaded_count == 1
    assert [w.filename for w in report.warnings] == ["short.docx"]


def test_upload_while_queued_is_conflict(db, make_session, make_docx, tmp_path):
    sid = make_session(db, status=SessionStatus.QUEUED)
    with pytest.raises(Conflict, match="add resumes"):
        IntakeService(db, tmp_path, max_upload_mb=1).upload(sid, [IncomingFile("a.docx", make_docx(LONG))])
    assert _cands(db, sid) == []


def test_upload_unknown_session_is_not_found(db, tmp_path):
    with pytest.raises(NotFound):
        IntakeService(db, tmp_path, max_upload_mb=1).upload("nope", [])


def test_import_while_processing_is_conflict(db, make_session, tmp_path):
    sid = make_session(db, status=SessionStatus.PROCESSING)
    with pytest.raises(Conflict):
        IntakeService(db, tmp_path, max_upload_mb=1).import_past(sid)


def test_import_copies_text_and_file_and_skips_duplicates(db, make_session, make_docx, tmp_path):
    for old in db.exec(select(Candidate)).all():  # DB is shared across tests; start clean
        db.delete(old)
    db.commit()
    src, dst = make_session(db), make_session(db)
    svc = IntakeService(db, tmp_path, max_upload_mb=1)
    doc = make_docx("Alice Smith\n" + LONG)
    svc.upload(src, [IncomingFile("a.docx", doc)])
    svc.upload(dst, [IncomingFile("mine.docx", make_docx("Bob Jones\n" + LONG))])
    db.add(Candidate(session_id=src, filename="legacy.pdf", original_text="Bob Jones\n" + LONG))
    db.commit()

    report = svc.import_past(dst)
    assert (report.imported, report.skipped_duplicates) == (1, 1)
    imported = next(c for c in _cands(db, dst) if c.imported_from_session == src)
    assert imported.filename == "a.docx"
    assert (tmp_path / dst / imported.stored_filename).read_bytes() == doc
    assert db.get(ScreeningSession, dst).total_resumes == 2


def _untouchable():
    raise AssertionError("files were read before the session was checked")
    yield  # pragma: no cover


def test_upload_checks_session_before_reading_any_file(db, make_session, tmp_path):
    svc = IntakeService(db, tmp_path, max_upload_mb=1)
    with pytest.raises(NotFound):
        svc.upload("nope", _untouchable())
    busy = make_session(db, status=SessionStatus.PROCESSING)
    with pytest.raises(Conflict):
        svc.upload(busy, _untouchable())


def test_upload_route_reads_nothing_for_unknown_or_busy_session(client, db, make_session, monkeypatch):
    from app.api.routes import candidates as candidates_routes

    reads = []

    def spy(filename, content):
        reads.append(filename)
        return IncomingFile(filename, content)

    monkeypatch.setattr(candidates_routes, "IncomingFile", spy)
    files = [("files", ("a.pdf", b"%PDF-1.4", "application/pdf"))]
    assert client.post("/api/screening/nope/upload", files=files).status_code == 404
    busy = make_session(db, status=SessionStatus.QUEUED)
    assert client.post(f"/api/screening/{busy}/upload", files=files).status_code == 409
    assert reads == []
