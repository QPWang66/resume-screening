from sqlmodel import Session, SQLModel, create_engine

from app.config import settings
from app.models import Candidate, CriteriaConversation, ScreeningSession  # noqa: F401

# Import all models to ensure SQLModel relationships resolve correctly
# This must happen before create_db_and_tables() is called

# check_same_thread=False is needed for SQLite
engine = create_engine(settings.DATABASE_URL, connect_args={"check_same_thread": False})


def create_db_and_tables():
    SQLModel.metadata.create_all(engine)
    _add_missing_columns()


def _add_missing_columns():
    # ponytail: create_all never alters existing tables; add new nullable columns by hand.
    # Switch to Alembic if a migration ever needs more than ADD COLUMN.
    with engine.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            existing = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table.name})")}
            for col in table.columns:
                if col.name not in existing:
                    col_type = col.type.compile(engine.dialect)
                    conn.exec_driver_sql(f"ALTER TABLE {table.name} ADD COLUMN {col.name} {col_type}")


def get_session():
    with Session(engine) as session:
        yield session
