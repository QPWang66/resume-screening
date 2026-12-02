import pytest

from app.domain.enums import SessionStatus
from app.domain.errors import Conflict, InvalidTransition
from app.domain.state import BUSY, TRANSITIONS, ensure_idle, transition


@pytest.mark.parametrize(
    "src,dst",
    [("draft", "queued"), ("completed", "criteria_updated"), ("processing", "queued"), ("failed", "queued")],
)
def test_allowed_transitions(src, dst):
    assert transition(src, SessionStatus(dst)) == dst


@pytest.mark.parametrize(
    "src,dst",
    [
        ("draft", "completed"),
        ("processing", "processing"),
        ("queued", "completed"),
        ("criteria_updated", "completed"),
    ],
)
def test_illegal_transitions_raise(src, dst):
    with pytest.raises(InvalidTransition):
        transition(src, SessionStatus(dst))


def test_invalid_transition_is_a_conflict_with_message():
    with pytest.raises(Conflict, match="Cannot go from draft to completed"):
        transition("draft", SessionStatus.COMPLETED)


def test_unknown_current_status_raises():
    with pytest.raises(InvalidTransition):
        transition("bogus", SessionStatus.QUEUED)


def test_table_covers_every_status():
    assert set(TRANSITIONS) == set(SessionStatus)
    assert {SessionStatus.QUEUED, SessionStatus.PROCESSING} == BUSY


def test_ensure_idle_blocks_busy_states():
    with pytest.raises(Conflict, match="while screening is running"):
        ensure_idle("queued", "refine criteria")
    with pytest.raises(Conflict):
        ensure_idle("processing", "delete")
    ensure_idle("completed", "refine criteria")  # no raise
