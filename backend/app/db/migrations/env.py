"""Alembic environment. The app passes its connection in `config.attributes["connection"]`
(see app.db.migrate); the `alembic` CLI falls back to settings.DATABASE_URL."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import Connection
from sqlmodel import SQLModel

import app.db.tables  # noqa: F401  (registers the tables; only autogenerate reads the metadata)
from app.core.config import Settings
from app.db.engine import make_engine

config = context.config
if config.config_file_name is not None:
    # CLI only: the app has configured logging already and must keep it
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = SQLModel.metadata


def _run(connection: Connection) -> None:
    # Batch mode lets future migrations alter columns on SQLite (copy-and-move tables)
    context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    raise SystemExit("Offline (--sql) migrations are not supported; run against a database.")

connection = config.attributes.get("connection")
if connection is not None:
    _run(connection)
else:
    engine = make_engine(Settings().DATABASE_URL)
    try:
        with engine.begin() as conn:
            _run(conn)
    finally:
        engine.dispose()
