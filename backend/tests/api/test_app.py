"""`create_app` builds a complete, independent app from the settings it is given."""

import logging

from fastapi.testclient import TestClient

from app.core.config import Settings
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
