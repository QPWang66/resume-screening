"""Bring a database to the latest schema at startup."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def upgrade_database(engine: Engine, revision: str = "head") -> None:
    """`alembic upgrade head` on `engine`. Works on fresh databases and on ones made by the
    pre-migration app (the baseline revision fills in whatever they lack). `revision`: tests
    stop at an older one to check a later migration's data handling."""
    config = Config()
    # Config values go through configparser interpolation, so a literal % must be doubled
    config.set_main_option("script_location", str(MIGRATIONS_DIR).replace("%", "%%"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, revision)
