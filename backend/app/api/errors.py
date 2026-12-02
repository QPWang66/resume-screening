"""Domain errors -> HTTP responses, in one place. Routes raise nothing HTTP-specific themselves.

Every body is {"detail": <the domain message>}: the messages are written for the reviewer and carry
no resume text, model output or traceback. Request validation keeps FastAPI's default 422 body."""

from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.domain.errors import Conflict, DomainError, LLMBadOutput, LLMUnavailable, NotFound, StorageError

# Subclasses follow their base: InvalidTransition is a Conflict, so it is a 409 too
STATUS: dict[type[DomainError], int] = {
    NotFound: 404,
    Conflict: 409,
    LLMUnavailable: 502,
    LLMBadOutput: 502,
    StorageError: 500,
}


def _responder(status: int) -> Callable[[Request, Exception], Awaitable[JSONResponse]]:
    async def respond(request: Request, exc: Exception) -> JSONResponse:
        detail = exc.message if isinstance(exc, DomainError) else ""
        return JSONResponse(status_code=status, content={"detail": detail})

    return respond


def register_exception_handlers(app: FastAPI) -> None:
    for kind, status in STATUS.items():
        app.add_exception_handler(kind, _responder(status))
