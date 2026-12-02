"""Sessions list, candidate review (decision/notes), .docx upload, delete, old-DB migration.

Run from backend/:  python -m pytest tests -q
"""

import os
import sqlite3
import tempfile

from sqlmodel import select

from app.db.engine import make_engine
from app.db.migrate import upgrade_database
from app.db.tables import Candidate, CriteriaConversation, Job
from app.domain.enums import JobStatus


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

    from app.db import engine as db_engine

    fresh = make_engine(f"sqlite:///{path}")
    monkeypatch.setattr(db_engine, "engine", fresh)
    upgrade_database(fresh)  # same startup logic, on the legacy DB

    cols = {r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(candidates)")}
    assert {"decision", "notes", "final_score"} <= cols, cols
    session_cols = {r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(screening_sessions)")}
    assert {"blind_mode", "insights_json"} <= session_cols, session_cols

    # The API reads through app.db.engine.engine, so it now serves the legacy DB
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


def test_delete_removes_every_child_row(client, db, make_session):
    # Foreign keys are enforced, so the session's rows in every child table must go first
    sid = make_session(db)
    db.add_all(
        [
            Candidate(session_id=sid, filename="a.pdf"),
            CriteriaConversation(session_id=sid, role="user", message="hi"),
            Job(session_id=sid, status=JobStatus.DONE),
        ]
    )
    db.commit()

    assert client.delete(f"/api/screening/{sid}").status_code == 200

    db.expire_all()
    for model in (Candidate, CriteriaConversation, Job):
        assert db.exec(select(model).where(model.session_id == sid)).all() == []


def test_fake_llm_fixture(client, fake_llm):
    import asyncio
    import json

    from app.domain.usage import TokenUsage

    fake = fake_llm([{"a": 1}])
    assert client.app.state.llm.provider is fake
    text, usage = asyncio.run(fake.complete_json("s", "u"))
    assert json.loads(text) == {"a": 1} and usage == TokenUsage(10, 5)
    assert fake.calls == [{"system": "s", "user": "u", "cache_system": False}]
    try:
        asyncio.run(fake.complete_json("s", "u"))
        raise AssertionError("expected exhaustion")
    except AssertionError as e:
        assert "exhausted" in str(e)


def test_api_name(client):
    assert client.app.title == "Resume Screener"


def _fresh_registry(tmp_path, **settings):
    from app.core.config import Settings
    from app.llm.registry import LLMRegistry

    return LLMRegistry(Settings(_env_file=None, **settings), tmp_path / "llm_settings.json")


def test_llm_settings_saved_locally_and_reloaded(client, monkeypatch, tmp_path):
    from app.llm.config import LLMConfig

    reg = _fresh_registry(tmp_path, ANTHROPIC_API_KEY=None)
    monkeypatch.setattr(client.app.state, "llm", reg)  # leave the shared registry alone
    r = client.post(
        "/api/config/llm",
        json={"provider": "anthropic", "model": "claude-sonnet-5-5", "api_key": "sk-ant-test"},
    )
    assert r.status_code == 200
    assert "sk-ant-test" not in r.text and r.json()["api_key"] == "***"
    saved = LLMConfig.model_validate_json((tmp_path / "llm_settings.json").read_text(encoding="utf-8"))
    assert (saved.provider, saved.model, saved.api_key) == ("anthropic", "claude-sonnet-5-5", "sk-ant-test")
    assert client.get("/api/config/llm").json() == {
        "provider": "anthropic",
        "model": "claude-sonnet-5-5",
        "base_url": None,
        "api_key": "***",
    }


def test_llm_status_and_models_use_the_registry(client, fake_llm, monkeypatch, tmp_path):
    fake_llm([], name="anthropic", model="claude-sonnet-5-5")
    online = {"status": "online", "provider": "anthropic", "model": "claude-sonnet-5-5"}
    assert client.get("/status/llm").json() == online
    assert client.get("/api/config/llm/status").json() == online
    assert client.get("/api/config/llm/models").json() == ["claude-sonnet-5-5"]

    monkeypatch.setattr(client.app.state, "llm", _fresh_registry(tmp_path, ANTHROPIC_API_KEY=None))
    offline = {"status": "offline", "provider": "anthropic", "error": "Client not initialized"}
    assert client.get("/status/llm").json() == offline
    assert client.get("/api/config/llm/models").json() == []
    assert client.get("/api/config/llm/models", params={"provider": "anthropic"}).json() == []


def test_no_provider_fails_criteria_generation_with_a_clear_message(client, monkeypatch, tmp_path):
    monkeypatch.setattr(client.app.state, "llm", _fresh_registry(tmp_path, ANTHROPIC_API_KEY=None))
    r = client.post("/api/screening/start", json={"job_description": "Backend developer", "keep_count": 5})
    assert r.status_code == 500
    assert "No AI provider is configured. Add an API key in Settings." in r.json()["detail"]
