from collections.abc import Mapping

from app.domain.enums import SessionStatus
from app.domain.errors import Conflict, InvalidTransition

S = SessionStatus

TRANSITIONS: Mapping[SessionStatus, frozenset[SessionStatus]] = {
    S.DRAFT: frozenset({S.QUEUED}),
    S.QUEUED: frozenset({S.PROCESSING, S.FAILED}),
    S.PROCESSING: frozenset({S.COMPLETED, S.FAILED, S.QUEUED}),  # QUEUED: restart recovery
    S.COMPLETED: frozenset({S.QUEUED, S.CRITERIA_UPDATED}),
    S.CRITERIA_UPDATED: frozenset({S.QUEUED}),
    S.FAILED: frozenset({S.QUEUED}),
}

BUSY: frozenset[SessionStatus] = frozenset({S.QUEUED, S.PROCESSING})


def transition(current: str, target: SessionStatus) -> SessionStatus:
    """Validate a status change; `current` is the raw stored string."""
    try:
        allowed = TRANSITIONS[SessionStatus(current)]
    except ValueError:
        allowed = frozenset()
    if target not in allowed:
        raise InvalidTransition(f"Cannot go from {current} to {target}")
    return target


def busy_conflict(action: str) -> Conflict:
    return Conflict(f"Cannot {action} while screening is running")


def ensure_idle(current: str, action: str) -> None:
    if current in BUSY:
        raise busy_conflict(action)
