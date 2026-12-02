import pytest
from sqlmodel import Session, SQLModel

from app.db.engine import make_engine
from app.db.tables import ScreeningSession


@pytest.fixture
def rdb(tmp_path):
    """Isolated session on a fresh file DB (foreign keys enforced)."""
    engine = make_engine(f"sqlite:///{tmp_path / 'repo.db'}")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s
    engine.dispose()


@pytest.fixture
def sess(rdb):
    s = ScreeningSession(job_description="jd", keep_count=3)
    rdb.add(s)
    rdb.commit()
    return s
