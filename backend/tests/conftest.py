"""Shared pytest fixtures. The app under test is built from fixed settings: never the developer's
`.env` or shell environment, so a local key or tuning can't reach a test."""

import asyncio
import io
import json
import os
import sys
import tempfile
from collections.abc import Callable

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import docx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core.config import Settings
from app.db.tables import Job, ScreeningSession
from app.domain.enums import JobStatus
from app.domain.usage import TokenUsage
from app.llm.provider import HealthStatus
from app.llm.registry import LLMRegistry
from app.main import create_app
from app.repositories.jobs import JobRepository
from app.services.scoring import ScoringRunner

# Settings read from the environment too: clear every variable they know, so a test that builds
# its own Settings(_env_file=None, ...) gets the defaults, the test paths below and what it passes
for _name in Settings.model_fields:
    os.environ.pop(_name, None)
    os.environ.pop(_name.lower(), None)

# Code that builds its own Settings() (the seed script's main) must still find the test database
_tmp = tempfile.mkdtemp(prefix="resume-screener-tests-")
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(_tmp, 'test.db')}"
os.environ["UPLOAD_DIR"] = os.path.join(_tmp, "uploads")
app = create_app(Settings(_env_file=None))


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:  # runs startup: migrations, LLM registry, job worker
        # No background loop in tests: it would claim other tests' jobs at random moments.
        # A test that wants queued jobs run calls `run_jobs()`.
        c.portal.call(app.state.worker.stop)
        yield c


@pytest.fixture
def engine(client):
    """The app's engine, created by the lifespan."""
    return client.app.state.engine


@pytest.fixture
def settings(client):
    """The app's settings; tests may monkeypatch attributes on it."""
    return client.app.state.settings


@pytest.fixture
def score_session(llm_registry, engine, settings):
    """`score_session(sid, concurrency=...)` scores one session as its job would, without the worker:
    a running job row, `ScoringRunner.run`, then the job closed (so a later run may start)."""

    def _score(sid: str, *, concurrency: int = settings.SCORING_CONCURRENCY) -> None:
        with Session(engine) as s:
            job = Job(session_id=sid, status=JobStatus.RUNNING, attempts=1)
            s.add(job)
            s.commit()
            s.refresh(job)
            s.expunge(job)
        asyncio.run(ScoringRunner(engine, llm_registry, concurrency).run(job))
        with Session(engine) as s:
            JobRepository(s).mark_done(job.id)
            s.commit()

    return _score


@pytest.fixture
def run_jobs(client):
    """`run_jobs()` runs every queued job to the end on the app's loop, like the worker would."""
    return lambda: client.portal.call(client.app.state.worker.run_until_idle)


@pytest.fixture
def db(engine):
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


class FakeLLMProvider:
    """An `LLMProvider` that replays canned replies. `responses` is a list consumed in order, or a
    callable `(system, user) -> reply`; a dict reply is sent as JSON text, a str reply verbatim."""

    def __init__(self, responses, *, name: str = "fake", model: str = "fake-model"):
        self.responses = responses
        self.name = name
        self.model = model
        self.calls: list[dict] = []
        self._i = 0

    async def complete_json(self, system, user, *, cache_system=False):
        self.calls.append({"system": system, "user": user, "cache_system": cache_system})
        if callable(self.responses):
            reply = self.responses(system, user)
        else:
            assert self._i < len(self.responses), "fake_llm responses exhausted"
            reply = self.responses[self._i]
            self._i += 1
        return (reply if isinstance(reply, str) else json.dumps(reply)), TokenUsage(10, 5)

    async def list_models(self):
        return [self.model]

    async def health(self):
        return HealthStatus(status="online", provider=self.name, model=self.model)


@pytest.fixture
def fake_provider():
    """The FakeLLMProvider class, for tests that drive a provider directly."""
    return FakeLLMProvider


@pytest.fixture
def llm_registry(client) -> LLMRegistry:
    """The app's registry, created by the lifespan (hence `client`)."""
    return client.app.state.llm


def _refuse(system, user):
    raise RuntimeError("Real LLM call in tests")


@pytest.fixture(autouse=True)
def _block_real_llm(llm_registry):
    """Every test starts with a provider that refuses to run; use fake_llm for canned replies."""
    llm_registry.override(FakeLLMProvider(_refuse, name="blocked", model="blocked"))
    yield
    llm_registry.override(None)


@pytest.fixture
def fake_llm(llm_registry):
    """`fake_llm(responses, name=..., model=...)` installs a FakeLLMProvider for this test."""
    previous = llm_registry.provider

    def _install(responses: "list[dict | str] | Callable", **kw) -> FakeLLMProvider:
        fake = FakeLLMProvider(responses, **kw)
        llm_registry.override(fake)
        return fake

    yield _install
    llm_registry.override(previous)
