"""Shared pytest fixtures. Env vars are set before `app` is imported."""

import io
import os
import sys
import tempfile
from collections.abc import Callable

_tmp = tempfile.mkdtemp(prefix="resume-screener-tests-")
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(_tmp, 'test.db')}"
os.environ["UPLOAD_DIR"] = os.path.join(_tmp, "uploads")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import docx  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session  # noqa: E402

from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import ScreeningSession  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:  # runs startup: create tables + add missing columns
        yield c


@pytest.fixture
def db():
    with Session(engine) as s:
        yield s


@pytest.fixture
def make_session():
    def _make(db: Session, **fields) -> str:
        fields.setdefault("job_description", "Test job description")
        fields.setdefault("keep_count", 5)
        s = ScreeningSession(**fields)
        db.add(s)
        db.commit()
        return s.id

    return _make


@pytest.fixture
def make_docx():
    def _make(text: str) -> bytes:
        """Each line is a paragraph; a line containing a tab becomes a table row."""
        d = docx.Document()
        for line in text.split("\n"):
            if "\t" in line:
                cells = line.split("\t")
                row = d.add_table(rows=1, cols=len(cells)).rows[0]
                for cell, val in zip(row.cells, cells, strict=False):
                    cell.text = val
            else:
                d.add_paragraph(line)
        buf = io.BytesIO()
        d.save(buf)
        return buf.getvalue()

    return _make


class FakeLLM:
    def __init__(self, responses):
        self.responses = responses
        self.calls: list[dict] = []
        self._i = 0

    async def generate_json(self, system, user, use_cache=True, **kw):
        self.calls.append({"system": system, "user": user})
        if callable(self.responses):
            payload = self.responses(system, user)
        else:
            assert self._i < len(self.responses), "fake_llm responses exhausted"
            payload = self.responses[self._i]
            self._i += 1
        usage = {
            "input_tokens": 10,
            "output_tokens": 5,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
        }
        return payload, usage


@pytest.fixture
def fake_llm(monkeypatch):
    def _install(responses: "list[dict] | Callable") -> FakeLLM:
        fake = FakeLLM(responses)
        monkeypatch.setattr("app.services.llm.client.llm_client.generate_json", fake.generate_json)
        return fake

    return _install


@pytest.fixture(autouse=True)
def _block_real_llm(monkeypatch):
    async def _blocked(*a, **kw):
        raise RuntimeError("Real LLM call in tests - patch generate_json or use fake_llm")

    monkeypatch.setattr("app.services.llm.client.llm_client.generate_json", _blocked)
