"""Engine construction and per-unit-of-work sessions."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Engine, event
from sqlmodel import Session, create_engine

from app.core.config import settings


def make_engine(url: str) -> Engine:
    """SQLite gets enforced foreign keys and WAL (readers don't block the scoring writer).
    Statement parameters are kept out of error messages: they can hold resume text, and a
    crashed job's exception is logged."""
    if not url.startswith("sqlite"):
        return create_engine(url, hide_parameters=True)
    engine = create_engine(url, connect_args={"check_same_thread": False}, hide_parameters=True)

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn: Any, _record: Any) -> None:
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()

    return engine


@contextmanager
def session_scope(engine: Engine) -> Iterator[Session]:
    """One session per unit of work; callers commit. Uncommitted work is rolled back on close."""
    with Session(engine) as session:
        yield session


# The process-wide engine, until the app factory builds and owns one.
engine = make_engine(settings.DATABASE_URL)


def get_session() -> Iterator[Session]:
    """FastAPI dependency. Reads the module attribute at call time so tests can swap the engine."""
    with session_scope(engine) as session:
        yield session
