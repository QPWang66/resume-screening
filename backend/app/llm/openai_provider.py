import logging

from openai import AsyncOpenAI, OpenAIError

from app.domain.errors import LLMUnavailable
from app.domain.usage import TokenUsage
from app.llm.config import is_blocked_model
from app.llm.provider import UNREACHABLE, HealthStatus

logger = logging.getLogger(__name__)


class OpenAICompatibleProvider:
    """OpenAI's API or any server that speaks it (Ollama, LM Studio, vLLM)."""

    name = "openai"

    def __init__(
        self, base_url: str, api_key: str | None, model: str, *, timeout: float, max_retries: int
    ) -> None:
        if is_blocked_model(model):
            raise ValueError(f"Model '{model}' is blocked in this app")
        self.model = model
        # The SDK requires a key; local servers such as Ollama ignore it
        self._client = AsyncOpenAI(
            base_url=base_url, api_key=api_key or "ollama", timeout=timeout, max_retries=max_retries
        )

    async def complete_json(
        self, system: str, user: str, *, cache_system: bool = False
    ) -> tuple[str, TokenUsage]:
        # cache_system is ignored: prompt caching here is automatic or unsupported
        try:
            response = await self._client.chat.completions.create(
                model=self.model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                temperature=0,
                response_format={"type": "json_object"},
            )
        except OpenAIError as e:
            logger.error(
                "LLM call failed: %s (provider=%s, model=%s)", type(e).__name__, self.name, self.model
            )
            # from None: the SDK error can quote the response body, which may echo the prompt
            raise LLMUnavailable(UNREACHABLE) from None

        text = response.choices[0].message.content or ""
        u = response.usage
        usage = TokenUsage(u.prompt_tokens, u.completion_tokens) if u else TokenUsage.ZERO
        return text, usage

    async def list_models(self) -> list[str]:
        try:
            page = await self._client.models.list()
        except Exception as e:
            logger.error("Failed to list models: %s (provider=%s)", type(e).__name__, self.name)
            return []
        return [m.id for m in page.data if not is_blocked_model(m.id)]

    async def health(self) -> HealthStatus:
        try:
            # Listing models is free and verifies connectivity + API key
            await self._client.models.list()
        except Exception as e:
            return HealthStatus(status="offline", provider=self.name, error=str(e))
        return HealthStatus(status="online", provider=self.name, model=self.model)
