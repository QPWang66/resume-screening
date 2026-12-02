"""Alembic upgrades: fresh databases, databases left by the pre-migration app, and reruns."""

import sqlite3
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel

from app.db.engine import make_engine
from app.db.migrate import upgrade_database
from app.db.tables import Candidate, Job, ScreeningSession
from app.domain.enums import Decision, JobStatus, SessionStatus
from app.domain.usage import TokenUsage

LEGACY_SQL = Path(__file__).with_name("legacy_schema.sql")
HEAD = "0003"


@pytest.fixture
def engine_for(tmp_path):
    """`engine_for(name)` → engine on a file DB in tmp_path; disposed after the test (Windows file locks)."""
    engines = []

    def _make(name: str = "test.db"):
        engine = make_engine(f"sqlite:///{tmp_path / name}")
        engines.append(engine)
        return engine

    yield _make
    for engine in engines:
        engine.dispose()


def _legacy_db(path: Path) -> None:
    con = sqlite3.connect(path)
    con.executescript(LEGACY_SQL.read_text(encoding="utf-8"))
    con.close()


def _columns(engine, table: str) -> set[str]:
    return {c["name"] for c in inspect(engine).get_columns(table)}


def _version(engine) -> str:
    with engine.connect() as conn:
        return conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()


def test_engine_enables_foreign_keys_and_wal(engine_for):
    with engine_for().connect() as conn:
        assert conn.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
        assert conn.execute(text("PRAGMA journal_mode")).scalar_one() == "wal"


def test_engine_keeps_parameters_out_of_errors(engine_for):
    engine = engine_for()
    with engine.connect() as conn:
        conn.execute(text("CREATE TABLE t (x TEXT UNIQUE)"))
        conn.execute(text("INSERT INTO t VALUES (:x)"), {"x": "RESUME-TEXT"})
        with pytest.raises(IntegrityError) as err:
            conn.execute(text("INSERT INTO t VALUES (:x)"), {"x": "RESUME-TEXT"})
    assert "RESUME-TEXT" not in str(err.value)


def test_fresh_db_upgrades_to_head(engine_for):
    engine = engine_for()
    upgrade_database(engine)

    tables = set(inspect(engine).get_table_names())
    assert {"screening_sessions", "candidates", "criteria_conversations", "jobs", "alembic_version"} <= tables
    assert _version(engine) == HEAD


def test_legacy_db_upgrades(tmp_path, engine_for):
    _legacy_db(tmp_path / "legacy.db")
    engine = engine_for("legacy.db")

    upgrade_database(engine)

    assert {"duplicate_of", "scored_criteria_version"} <= _columns(engine, "candidates")
    assert "jobs" in inspect(engine).get_table_names()
    assert _version(engine) == HEAD
    with engine.connect() as conn:
        sessions = dict(conn.execute(text("SELECT id, status FROM screening_sessions")).all())
        assert sessions == {"legacy-done": "completed", "legacy-stuck": "processing"}
        rows = conn.execute(
            text("SELECT id, decision, category_scores_json, duplicate_of FROM candidates ORDER BY id")
        ).all()
        assert [(r.id, r.decision, r.duplicate_of) for r in rows] == [
            ("cand-jane", "shortlist", None),
            ("cand-joe", None, None),
        ]
        assert rows[0].category_scores_json == '{"skills": {"score": 90, "evidence": "Ten years of SQL"}}'
        assert conn.execute(text("SELECT count(*) FROM criteria_conversations")).scalar_one() == 1

    with Session(engine) as db:
        jane = db.get(Candidate, "cand-jane")
        assert jane.category_scores == {"skills": {"score": 90, "evidence": "Ten years of SQL"}}
        assert jane.strengths == ["SQL"] and jane.decision == Decision.SHORTLIST
        done = db.get(ScreeningSession, "legacy-done")
        assert done.criteria == {"must_have": ["sql"]} and done.insights == {"summary": "Strong pool"}
        assert done.status == SessionStatus.COMPLETED


def test_upgrade_is_rerunnable(tmp_path, engine_for):
    _legacy_db(tmp_path / "legacy.db")
    engine = engine_for("legacy.db")

    upgrade_database(engine)
    upgrade_database(engine)

    assert _version(engine) == HEAD
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM candidates")).scalar_one() == 2


def test_migrations_match_models(engine_for):
    """A model change without a migration fails here. Column types are not compared: the
    migrations freeze the SQL types already on disk (JSON columns are VARCHAR there)."""
    engine = engine_for()
    upgrade_database(engine)

    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": False})
        assert compare_metadata(ctx, SQLModel.metadata) == []


def test_partial_index_matches_model(engine_for):
    """compare_metadata ignores an index's WHERE clause, so compare the SQLite DDL itself."""
    migrated, created = engine_for("migrated.db"), engine_for("created.db")
    upgrade_database(migrated)
    SQLModel.metadata.create_all(created)

    def ddl(engine):
        with engine.connect() as conn:
            sql = conn.execute(
                text("SELECT sql FROM sqlite_master WHERE name = 'uq_jobs_active_session'")
            ).scalar_one()
        return " ".join(sql.replace('"', "").split())

    assert ddl(migrated) == ddl(created)
    assert ddl(migrated).endswith("WHERE status IN ('queued', 'running')")


def test_status_roundtrip_stores_lowercase(db, make_session):
    sid = make_session(db, status=SessionStatus.QUEUED)
    db.add(Candidate(session_id=sid, filename="a.pdf", decision=Decision.SHORTLIST))
    db.commit()

    assert (
        db.execute(text("SELECT status FROM screening_sessions WHERE id = :id"), {"id": sid}).scalar_one()
        == "queued"
    )
    raw = db.execute(text("SELECT decision FROM candidates WHERE session_id = :id"), {"id": sid}).scalar_one()
    assert raw == "shortlist"


def test_json_columns_store_json_text_and_sql_null(db, make_session):
    sid = make_session(db, criteria={"must_have": ["sql"]})
    db.add(Candidate(session_id=sid, filename="a.pdf", concerns=["No cloud"]))
    db.commit()

    row = db.execute(
        text("SELECT concerns_json, strengths_json FROM candidates WHERE session_id = :id"), {"id": sid}
    ).one()
    assert row.concerns_json == '["No cloud"]'
    assert row.strengths_json is None  # SQL NULL, not the JSON text 'null'
    raw = db.execute(
        text("SELECT criteria_json FROM screening_sessions WHERE id = :id"), {"id": sid}
    ).scalar_one()
    assert raw == '{"must_have": ["sql"]}'


def test_session_usage_accumulates():
    s = ScreeningSession(job_description="x", keep_count=1)
    assert s.usage == TokenUsage.ZERO
    s.add_usage(TokenUsage(10, 5, 2, 1))
    s.add_usage(TokenUsage(1, 1))
    assert s.usage == TokenUsage(11, 6, 2, 1)
    assert (s.total_input_tokens, s.total_cache_read_tokens) == (11, 1)


def test_job_defaults_and_session_foreign_key(db, make_session):
    sid = make_session(db)
    job = Job(session_id=sid)
    db.add(job)
    db.commit()

    assert (job.status, job.resumed, job.attempts, job.error) == (JobStatus.QUEUED, False, 0, None)
    assert db.execute(text("SELECT status FROM jobs WHERE id = :id"), {"id": job.id}).scalar_one() == "queued"

    db.add(Job(session_id="no-such-session"))
    with pytest.raises(IntegrityError):  # PRAGMA foreign_keys=ON
        db.commit()
    db.rollback()


def test_jobs_allow_one_active_run_per_session(engine_for):
    engine = engine_for()
    upgrade_database(engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO screening_sessions (id, job_description, keep_count, criteria_version, total_resumes, processed_count, qualified_count, total_input_tokens, total_output_tokens, total_cache_creation_tokens, total_cache_read_tokens, status, blind_mode, created_at) VALUES ('s', 'jd', 1, 1, 0, 0, 0, 0, 0, 0, 0, 'queued', 0, '2026-01-01')"
            )
        )

    def add(job_id: str, status: str) -> None:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO jobs (id, session_id, status, resumed, attempts, created_at) VALUES (:id, 's', :st, 0, 0, '2026-01-01')"
                ),
                {"id": job_id, "st": status},
            )

    add("done-1", "done")
    add("done-2", "done")  # finished runs don't count
    add("active", "running")
    with pytest.raises(IntegrityError):
        add("second", "queued")


def test_upgrade_retires_duplicate_active_jobs(engine_for):
    """A database at 0002 may already hold two active jobs for one session; the oldest keeps running."""
    engine = engine_for()
    upgrade_database(engine, "0002")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO screening_sessions (id, job_description, keep_count, criteria_version, total_resumes, processed_count, qualified_count, total_input_tokens, total_output_tokens, total_cache_creation_tokens, total_cache_read_tokens, status, blind_mode, created_at) VALUES ('s', 'jd', 1, 1, 0, 0, 0, 0, 0, 0, 0, 'queued', 0, '2026-01-01')"
            )
        )
        for job_id, status, created in [
            ("old", "queued", "2026-01-01 00:00:00"),
            ("new", "queued", "2026-01-02 00:00:00"),
        ]:
            conn.execute(
                text(
                    "INSERT INTO jobs (id, session_id, status, resumed, attempts, created_at) VALUES (:id, 's', :st, 0, 0, :c)"
                ),
                {"id": job_id, "st": status, "c": created},
            )

    upgrade_database(engine)

    with engine.connect() as conn:
        rows = dict(conn.execute(text("SELECT id, status FROM jobs")).all())
        assert rows == {"old": "queued", "new": "failed"}
        assert conn.execute(text("SELECT finished_at FROM jobs WHERE id = 'new'")).scalar_one() is not None
