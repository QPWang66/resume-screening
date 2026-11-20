"""Sessions list, candidate review (decision/notes), .docx upload, delete, old-DB migration.

Run from backend/:  python -m pytest tests   (or: python tests/test_features.py)
"""
import io
import os
import sqlite3
import sys
import tempfile

tmp = tempfile.mkdtemp()
db_path = os.path.join(tmp, "test.db")
os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
os.environ["UPLOAD_DIR"] = os.path.join(tmp, "uploads")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# An old database: candidates table without the new decision/notes columns
con = sqlite3.connect(db_path)
con.execute("CREATE TABLE candidates (id VARCHAR PRIMARY KEY, session_id VARCHAR, filename VARCHAR)")
con.commit()
con.close()

import docx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from app.database import engine  # noqa: E402
from app.models import ScreeningSession  # noqa: E402
from sqlmodel import Session  # noqa: E402


def make_docx() -> bytes:
    d = docx.Document()
    d.add_paragraph("Jane Doe - Senior Data Analyst")
    d.add_paragraph("Five years of SQL, Python and Power BI building dashboards for finance teams.")
    t = d.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text = "Skills"
    t.rows[0].cells[1].text = "Tableau"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_flow():
    with TestClient(app) as client:  # runs startup -> create tables + add missing columns
        cols = {r[1] for r in sqlite3.connect(db_path).execute("PRAGMA table_info(candidates)")}
        assert {"decision", "notes", "final_score"} <= cols, cols

        with Session(engine) as db:  # skip /start: it calls the LLM
            s = ScreeningSession(job_description="\n  Senior Data Analyst\nWe need SQL.", keep_count=5)
            db.add(s)
            db.commit()
            sid = s.id

        r = client.post(f"/api/screening/{sid}/upload", files=[
            ("files", ("jane.docx", make_docx(), "application/octet-stream")),
            ("files", ("evil.exe", b"MZ", "application/octet-stream")),
            ("files", ("fake.docx", b"not a zip", "application/octet-stream")),
        ])
        body = r.json()
        assert body["uploaded_count"] == 1, body
        assert {f["filename"] for f in body["failed_files"]} == {"evil.exe", "fake.docx"}

        cid = client.get(f"/api/screening/{sid}/candidate/x")  # 404 path
        assert cid.status_code == 404

        sessions = client.get("/api/screening/sessions").json()
        assert sessions[0]["title"] == "Senior Data Analyst"

        with Session(engine) as db:
            from app.models import Candidate
            from sqlmodel import select
            cand = db.exec(select(Candidate).where(Candidate.session_id == sid)).one()
            assert "Tableau" in cand.original_text and "Power BI" in cand.original_text
            cid = cand.id

        r = client.patch(f"/api/screening/{sid}/candidate/{cid}", json={"decision": "shortlist", "notes": "Call Monday"})
        assert r.json() == {"id": cid, "decision": "shortlist", "notes": "Call Monday"}
        r = client.patch(f"/api/screening/{sid}/candidate/{cid}", json={"notes": "Called"})  # decision untouched
        assert r.json()["decision"] == "shortlist"
        assert client.patch(f"/api/screening/{sid}/candidate/{cid}", json={"decision": "hire"}).status_code == 422
        assert client.get("/api/screening/sessions").json()[0]["shortlisted_count"] == 1

        csv_text = client.get(f"/api/screening/{sid}/export").text
        assert "Decision,Notes" in csv_text and "Shortlist,Called" in csv_text

        resume = client.get(f"/api/screening/{sid}/resume/{cid}")
        assert resume.status_code == 200 and resume.content.startswith(b"PK")

        assert client.delete(f"/api/screening/{sid}").status_code == 200
        assert client.get("/api/screening/sessions").json() == []
        assert not os.path.exists(os.path.join(os.environ["UPLOAD_DIR"], sid))


def test_titles():
    from app.api.screening import _session_title
    T = lambda jd, title=None: _session_title(ScreeningSession(job_description=jd, keep_count=1, title=title))
    assert T("Job Summary\nWe are seeking a Data Analyst Intern to join our team.") == "Data Analyst Intern"
    assert T("Job Summary:\nSenior Engineer\nBuild things.") == "Senior Engineer"
    assert T("anything", title="  QA Lead ") == "QA Lead"


if __name__ == "__main__":
    test_titles()
    test_flow()
    print("ok")
