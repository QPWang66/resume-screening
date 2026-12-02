"""Domain errors reach the client as {"detail": <message>} with one status per error kind."""

import logging
from types import SimpleNamespace

from app.core.config import Settings
from app.db.tables import Candidate
from app.domain.enums import SessionStatus
from app.llm.config import LLMConfig
from app.llm.registry import LLMRegistry

DRAFT = {"human_readable": "Must know Python.", "structured": {"must_have": ["python"]}}


def _registry(tmp_path, **overrides) -> LLMRegistry:
    values = {"ANTHROPIC_API_KEY": None, "LLM_PROVIDER": "anthropic", **overrides}
    return LLMRegistry(Settings(_env_file=None, **values), tmp_path / "llm_settings.json")


def _with_resume(db, make_session) -> str:
    sid = make_session(db)
    db.add(Candidate(session_id=sid, filename="a.docx", original_text="resume"))
    db.commit()
    return sid


def test_process_twice_returns_409(client, db, make_session):
    sid = _with_resume(db, make_session)
    assert client.post(f"/api/screening/{sid}/process").status_code == 202
    r = client.post(f"/api/screening/{sid}/process")
    assert r.status_code == 409 and "running" in r.json()["detail"]


def test_start_without_llm_returns_502(client, monkeypatch, tmp_path):
    monkeypatch.setattr(client.app.state, "llm", _registry(tmp_path))  # no provider configured
    r = client.post("/api/screening/start", json={"job_description": "x", "keep_count": 5})
    assert r.status_code == 502 and "Settings" in r.json()["detail"] and "Traceback" not in r.text
    assert r.json() == {
        "detail": "Criteria generation failed: No AI provider is configured. Add an API key in Settings."
    }


def test_refine_with_unusable_reply_returns_502(client, db, make_session, fake_llm):
    sid = make_session(db, criteria_human_readable="x")
    fake_llm(["not json", "not json"])
    r = client.post(f"/api/screening/{sid}/criteria/refine", json={"feedback": "Add SQL"})
    assert r.status_code == 502
    assert r.json() == {"detail": "The AI returned an unusable answer. Try again."}


def test_unknown_session_is_404(client):
    for method, path in [
        ("GET", "/api/screening/nope"),
        ("GET", "/api/screening/nope/results"),
        ("DELETE", "/api/screening/nope"),
        ("POST", "/api/screening/nope/process"),
        ("GET", "/api/screening/nope/export"),
        ("GET", "/api/screening/nope/report"),
    ]:
        r = client.request(method, path)
        assert r.status_code == 404, (method, path)
        assert r.json() == {"detail": "Session not found"}


def test_delete_while_screening_runs_is_409_and_keeps_the_session(client, db, make_session):
    for status in (SessionStatus.QUEUED, SessionStatus.PROCESSING):
        sid = make_session(db, status=status)
        r = client.delete(f"/api/screening/{sid}")
        assert r.status_code == 409
        assert r.json() == {"detail": "Cannot delete this session while screening is running"}
        assert client.get(f"/api/screening/{sid}").status_code == 200


def test_upload_hides_unexpected_parser_errors(client, db, make_session, make_docx, monkeypatch, caplog):
    def boom(content):
        raise RuntimeError("SECRET-RESUME-LINE")

    monkeypatch.setattr("app.services.intake.extract_text_from_docx", boom)
    sid = make_session(db)
    files = [
        ("files", ("a.docx", make_docx("hello"), "application/octet-stream")),
        ("files", ("b.exe", b"MZ", "application/octet-stream")),
    ]
    with caplog.at_level(logging.DEBUG):
        r = client.post(f"/api/screening/{sid}/upload", files=files)
    assert r.status_code == 200
    assert r.json()["failed_files"] == [
        {"filename": "a.docx", "error": "Could not read this file"},
        {"filename": "b.exe", "error": "Only PDF and Word (.docx) files are accepted"},  # ours: kept
    ]
    assert "SECRET-RESUME-LINE" not in r.text
    assert "SECRET-RESUME-LINE" not in "\n".join(rec.getMessage() for rec in caplog.records)


def test_model_listing_never_sends_the_stored_key_elsewhere(client, monkeypatch, tmp_path):
    made: list[dict] = []

    async def list_models():
        return SimpleNamespace(data=[SimpleNamespace(id="m1")])

    def fake_client(**kw):
        made.append(kw)
        return SimpleNamespace(models=SimpleNamespace(list=list_models), **kw)

    monkeypatch.setattr("app.llm.openai_provider.AsyncOpenAI", fake_client)
    reg = _registry(tmp_path)
    reg.configure(LLMConfig(provider="openai", model="m1", base_url="http://mine.local/v1", api_key="sk-x"))
    monkeypatch.setattr(client.app.state, "llm", reg)
    made.clear()

    def models(base_url):
        return client.get("/api/config/llm/models", params={"provider": "openai", "base_url": base_url})

    assert models("http://evil.invalid/v1").json() == ["m1"]
    assert models("http://mine.local/v1").json() == ["m1"]
    sent = [(kw["base_url"], kw["api_key"]) for kw in made]
    assert sent == [
        ("http://evil.invalid/v1", "ollama"),  # the SDK's placeholder: no key
        ("http://mine.local/v1", "sk-x"),  # the configured URL: the configured key
    ]


def test_cors_exposes_request_id(client):
    r = client.get("/health", headers={"Origin": "http://localhost:5173"})
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "x-request-id" in r.headers["access-control-expose-headers"].lower()


def test_each_domain_error_maps_to_one_status(tmp_path):
    from fastapi.testclient import TestClient

    from app.domain.errors import (
        Conflict,
        InvalidTransition,
        LLMBadOutput,
        LLMUnavailable,
        NotFound,
        StorageError,
    )
    from app.main import create_app

    app = create_app(Settings(_env_file=None, DATABASE_URL=f"sqlite:///{tmp_path / 'x.db'}"))
    cases = {
        NotFound: 404,
        Conflict: 409,
        InvalidTransition: 409,
        LLMUnavailable: 502,
        LLMBadOutput: 502,
        StorageError: 500,
    }
    for kind in cases:

        def boom(kind=kind):
            raise kind(f"{kind.__name__} happened")

        app.add_api_route(f"/boom/{kind.__name__}", boom)
        app.router.routes.insert(0, app.router.routes.pop())  # ahead of the UI mount at "/"
    c = TestClient(app)  # no lifespan needed: nothing touches the database
    for kind, status in cases.items():
        r = c.get(f"/boom/{kind.__name__}")
        assert (r.status_code, r.json()) == (status, {"detail": f"{kind.__name__} happened"})
