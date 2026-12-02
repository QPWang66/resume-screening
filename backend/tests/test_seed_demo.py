import pytest
from sqlmodel import Session, select

from app.db.tables import ScreeningSession
from app.domain.enums import SessionStatus
from app.repositories.sessions import SessionRepository
from app.services.review import ReviewService
from scripts import seed_demo


def _demo_ids(engine) -> list[str]:
    with Session(engine) as s:
        rows = s.exec(select(ScreeningSession).where(ScreeningSession.title == seed_demo.DEMO_TITLE))
        return [r.id for r in rows.all()]


@pytest.fixture
def clean_demo(engine):
    """The test database is shared: remove the demo screening before and after."""

    def _clear() -> None:
        with Session(engine) as s:
            for sid in _demo_ids(engine):
                SessionRepository(s).delete_cascade(sid)
            s.commit()

    _clear()
    yield
    _clear()


def test_seed_creates_completed_session(engine, settings, clean_demo):
    sid = seed_demo.seed(engine)
    assert sid is not None

    with Session(engine) as db:
        results = ReviewService(db, settings).results(sid)
        detail = ReviewService(db, settings).candidate_detail(sid, results.candidates[0].id)
        flagged = [
            ReviewService(db, settings).candidate_detail(sid, c.id).unverified_evidence
            for c in results.candidates
        ]

    s = results.session
    assert (s.title, s.status) == ("Senior Data Engineer", SessionStatus.COMPLETED)
    assert (s.total_resumes, s.processed_count, s.qualified_count) == (6, 6, 4)
    assert (s.total_input_tokens, s.total_output_tokens) == (0, 0)  # no model was called
    assert len(results.candidates) == 6 and results.insights["summary"]
    # Ranked like a real run: dealbreakers passed first, then score
    scores = [(c.passed_dealbreakers, c.final_score) for c in results.candidates]
    assert scores == sorted(scores, reverse=True)
    # Obviously fictional people
    assert all("example" in c.filename or "sample" in c.filename for c in results.candidates)
    assert detail.scored_model == seed_demo.DEMO_STAMP
    # Exactly one hand-planted quote is missing from its resume, to show the evidence check
    assert sum(len(f) for f in flagged) == 1


def test_seed_is_idempotent(engine, clean_demo):
    assert seed_demo.seed(engine) is not None
    assert seed_demo.seed(engine) is None
    assert len(_demo_ids(engine)) == 1


def test_main_migrates_seeds_and_reports(engine, clean_demo, capsys):
    assert seed_demo.main() == 0
    assert "Added" in capsys.readouterr().out
    assert seed_demo.main() == 0
    assert "already exists" in capsys.readouterr().out
    assert len(_demo_ids(engine)) == 1
