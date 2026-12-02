"""The one seam between the app and any model vendor."""

from typing import Literal, Protocol

from pydantic import BaseModel

from app.domain.usage import TokenUsage

# Shown to the user when a provider call fails at the transport/API level
UNREACHABLE = "The AI service could not be reached. Check the API key and model in Settings."


class HealthStatus(BaseModel):
    status: Literal["online", "offline"]
    provider: str
    model: str | None = None
    error: str | None = None


class LLMProvider(Protocol):
    """A model that answers with JSON text. Parsing and validation live in `structured_call`."""

    name: str
    model: str

    async def complete_json(
        self, system: str, user: str, *, cache_system: bool = False
    ) -> tuple[str, TokenUsage]: ...

    async def list_models(self) -> list[str]: ...

    async def health(self) -> HealthStatus: ...
