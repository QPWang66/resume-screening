"""Domain errors -> HTTP errors, in one place for the routes.

Interim: a context manager the routes wrap their service call in. To be replaced by app-level
exception handlers, after which routes need no wrapping at all."""

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import HTTPException

from app.domain.errors import Conflict, LLMBadOutput, LLMUnavailable, NotFound


@contextmanager
def http_errors(*, llm_status: int = 502, llm_detail: str = "{}") -> Iterator[None]:
    """`llm_status`/`llm_detail` keep a route's historical answer to an LLM failure;
    `llm_detail` is a format string receiving the error message."""
    try:
        yield
    except NotFound as e:
        raise HTTPException(status_code=404, detail=e.message) from None
    except Conflict as e:  # includes InvalidTransition
        raise HTTPException(status_code=409, detail=e.message) from None
    except (LLMUnavailable, LLMBadOutput) as e:
        raise HTTPException(status_code=llm_status, detail=llm_detail.format(e.message)) from None
