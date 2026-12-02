"""Stdout logging with a per-request ID on every record."""

import logging
import sys
from collections.abc import Callable
from contextvars import ContextVar
from typing import Any

FORMAT = "%(asctime)s %(levelname)s %(name)s [%(request_id)s] %(message)s"
_HANDLER_NAME = "app-stdout"

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")


class _RequestIdRecords:
    """Log record factory that stamps each record with the current request ID."""

    def __init__(self, inner: Callable[..., logging.LogRecord]) -> None:
        self.inner = inner

    def __call__(self, *args: Any, **kwargs: Any) -> logging.LogRecord:
        record = self.inner(*args, **kwargs)
        record.request_id = request_id_var.get()
        return record


def install_record_factory() -> None:
    """Idempotent. A record factory (not a handler filter) so every record carries request_id,
    including ones captured by handlers we don't own, e.g. pytest's caplog."""
    current = logging.getLogRecordFactory()
    if not isinstance(current, _RequestIdRecords):
        logging.setLogRecordFactory(_RequestIdRecords(current))


def configure_logging(level: str = "INFO") -> None:
    """Idempotent: safe to call repeatedly; only one stdout handler is ever installed."""
    install_record_factory()
    root = logging.getLogger()
    root.setLevel(level.upper())
    if any(h.get_name() == _HANDLER_NAME for h in root.handlers):
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.set_name(_HANDLER_NAME)
    handler.setFormatter(logging.Formatter(FORMAT))
    root.addHandler(handler)
