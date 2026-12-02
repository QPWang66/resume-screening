"""`create_app` builds a complete, independent app from the settings it is given."""

import logging

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.domain.errors import LLMUnavailable
from app.main import create_app


def test_create_app_builds_an_independent_app(tmp_path, monkeypatch):
    # A record logged before the app starts still carries request_id
    monkeypatch.setattr(logging, "_logRecordFactory", logging.LogRecord)
    settings = Settings(
        _env_file=None,
        DATABASE_URL=f"sqlite:///{tmp_path / 'other.db'}",
        UPLOAD_DIR=str(tmp_path / "uploads"),
        ANTHROPIC_API_KEY=None,
    )
    app = create_app(settings)
    record = logging.getLogger("x").makeRecord("x", logging.INFO, __file__, 1, "m", None, None)
    assert record.request_id == "-"
    assert app.state.settings is settings

    with TestClient(app) as c:  # its own database, migrated on startup
        assert c.get("/api/screening/sessions").json() == []
        assert app.state.engine.url.database == str(tmp_path / "other.db")


def test_no_settings_in_the_run_read_the_local_env_file(settings, llm_registry):
    """The suite's app, `app.main.app` (built at import) and a bare Settings() all have default
    values, the temporary database and no API key. Booleans only: a failure must not print a key."""
    import app.core.config
    import app.main

    assert not hasattr(app.core.config, "settings")  # no import-time Settings() left to leak
    defaults = Settings.model_construct().model_dump(exclude={"DATABASE_URL", "UPLOAD_DIR"})
    for s in (settings, app.main.app.state.settings, Settings()):
        uses_temp_db = s.DATABASE_URL == settings.DATABASE_URL and "resume-screener-tests-" in s.DATABASE_URL
        has_key = s.ANTHROPIC_API_KEY is not None
        all_defaults = s.model_dump(exclude={"DATABASE_URL", "UPLOAD_DIR"}) == defaults
        assert uses_temp_db
        assert not has_key
        assert all_defaults
    llm_registry.override(None)
    with pytest.raises(LLMUnavailable):
        _ = llm_registry.provider  # no real provider behind the test override
