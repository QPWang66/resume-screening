"""Sessions list, candidate review (decision/notes), .docx upload, delete, old-DB migration.

Run from backend/:  python -m pytest tests -q
"""

import os
import sqlite3
import tempfile

from sqlmodel import create_engine, select

from app.models import Candidate, ScreeningSession


def test_legacy_schema_gets_new_columns(client, monkeypatch):
    # An old database: candidates table without the new decision/notes columns,
    # screening_sessions without insights_json/blind_mode, holding one old row
    path = os.path.join(tempfile.mkdtemp(), "legacy.db")
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE candidates (id VARCHAR PRIMARY KEY, session_id VARCHAR, filename VARCHAR)")
    con.execute(
        "CREATE TABLE screening_sessions (id VARCHAR PRIMARY KEY, title VARCHAR, job_description VARCHAR NOT NULL,"
        " keep_count INTEGER NOT NULL, hr_notes VARCHAR, criteria_human_readable VARCHAR, criteria_json VARCHAR,"
        " criteria_version INTEGER NOT NULL, total_resumes INTEGER NOT NULL, processed_count INTEGER NOT NULL,"
        " qualified_count INTEGER NOT NULL, total_input_tokens INTEGER NOT NULL, total_output_tokens INTEGER NOT NULL,"
        " total_cache_creation_tokens INTEGER NOT NULL, total_cache_read_tokens INTEGER NOT NULL,"
        " status VARCHAR NOT NULL, created_at DATETIME NOT NULL, criteria_locked_at DATETIME)"
    )
    con.execute(
        "INSERT INTO screening_sessions VALUES ('legacy-1', 'Old role', 'JD', 5, NULL, NULL, NULL, 1, 0, 0, 0,"
        " 0, 0, 0, 0, 'completed', '2025-01-01 00:00:00', NULL)"
    )
    con.commit()
    con.close()

    import app.database as database

    fresh = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
    monkeypatch.setattr(database, "engine", fresh)
    database.create_db_and_tables()  # same startup logic, on the legacy DB

    cols = {r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(candidates)")}
    assert {"decision", "notes", "final_score"} <= cols, cols
    session_cols = {r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(screening_sessions)")}
    assert {"blind_mode", "insights_json"} <= session_cols, session_cols

    # The API reads through database.engine, so it now serves the legacy DB
    r = client.get("/api/screening/legacy-1")
    assert r.status_code == 200, r.text
    assert r.json()["blind_mode"] is False
    fresh.dispose()


def test_flow(client, db, make_session, make_docx):
    sid = make_session(db, job_description="\n  Senior Data Analyst\nWe need SQL.", keep_count=5)

    docx_bytes = make_docx(
        "Jane Doe - Senior Data Analyst\n"
        "Five years of SQL, Python and Power BI building dashboards for finance teams.\n"
        "Skills\tTableau"
    )
    r = client.post(
        f"/api/screening/{sid}/upload",
        files=[
            ("files", ("jane.docx", docx_bytes, "application/octet-stream")),
            ("files", ("evil.exe", b"MZ", "application/octet-stream")),
            ("files", ("fake.docx", b"not a zip", "application/octet-stream")),
        ],
    )
    body = r.json()
    assert body["uploaded_count"] == 1, body
    assert {f["filename"] for f in body["failed_files"]} == {"evil.exe", "fake.docx"}

    cid = client.get(f"/api/screening/{sid}/candidate/x")  # 404 path
    assert cid.status_code == 404

    def mine():
        return next(s for s in client.get("/api/screening/sessions").json() if s["id"] == sid)

    assert mine()["title"] == "Senior Data Analyst"

    db.expire_all()
    cand = db.exec(select(Candidate).where(Candidate.session_id == sid)).one()
    assert "Tableau" in cand.original_text and "Power BI" in cand.original_text
    cid = cand.id

    r = client.patch(
        f"/api/screening/{sid}/candidate/{cid}", json={"decision": "shortlist", "notes": "Call Monday"}
    )
    assert r.json() == {"id": cid, "decision": "shortlist", "notes": "Call Monday"}
    r = client.patch(f"/api/screening/{sid}/candidate/{cid}", json={"notes": "Called"})  # decision untouched
    assert r.json()["decision"] == "shortlist"
    assert client.patch(f"/api/screening/{sid}/candidate/{cid}", json={"decision": "hire"}).status_code == 422
    assert mine()["shortlisted_count"] == 1

    csv_text = client.get(f"/api/screening/{sid}/export").text
    assert "Decision,Notes" in csv_text and "Shortlist,Called" in csv_text

    resume = client.get(f"/api/screening/{sid}/resume/{cid}")
    assert resume.status_code == 200 and resume.content.startswith(b"PK")

    assert client.delete(f"/api/screening/{sid}").status_code == 200
    assert all(s["id"] != sid for s in client.get("/api/screening/sessions").json())
    assert not os.path.exists(os.path.join(os.environ["UPLOAD_DIR"], sid))


def test_titles():
    from app.api.screening import _session_title

    def T(jd, title=None):
        return _session_title(ScreeningSession(job_description=jd, keep_count=1, title=title))

    assert T("Job Summary\nWe are seeking a Data Analyst Intern to join our team.") == "Data Analyst Intern"
    assert T("Job Summary:\nSenior Engineer\nBuild things.") == "Senior Engineer"
    assert T("anything", title="  QA Lead ") == "QA Lead"


def test_fake_llm_fixture(fake_llm):
    import asyncio

    from app.services.llm.client import llm_client

    fake = fake_llm([{"a": 1}])
    payload, usage = asyncio.run(llm_client.generate_json(system="s", user="u"))
    assert payload == {"a": 1} and usage["input_tokens"] == 10
    assert fake.calls == [{"system": "s", "user": "u"}]
    try:
        asyncio.run(llm_client.generate_json(system="s", user="u"))
        raise AssertionError("expected exhaustion")
    except AssertionError as e:
        assert "exhausted" in str(e)


def test_api_name(client):
    assert client.app.title == "Resume Screener"


def test_llm_settings_saved_locally_and_reloaded(client, monkeypatch, tmp_path):
    from app.services.llm import client as c

    monkeypatch.setattr(c, "SAVED_CONFIG", tmp_path / "llm_settings.json")
    monkeypatch.setattr(c.llm_client, "configure", lambda cfg: None)  # leave the shared client alone
    r = client.post(
        "/api/config/llm",
        json={"provider": "anthropic", "model": "claude-sonnet-5-5", "api_key": "sk-ant-test"},
    )
    assert r.status_code == 200
    assert "sk-ant-test" not in r.text
    saved = c.load_saved_config()
    assert (saved.provider, saved.model, saved.api_key) == ("anthropic", "claude-sonnet-5-5", "sk-ant-test")
    c.SAVED_CONFIG.write_text("not json", encoding="utf-8")
    assert c.load_saved_config() is None  # a broken file falls back to .env defaults


def test_pasted_api_key_is_trimmed():
    from app.schemas.config import LLMConfig

    assert LLMConfig(provider="anthropic", model="m", api_key="  sk-ant-x\n").api_key == "sk-ant-x"
    assert LLMConfig(provider="anthropic", model="m", api_key="   ").api_key is None
