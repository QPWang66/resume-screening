import logging

from anthropic import AnthropicError, AsyncAnthropic
from anthropic.types import TextBlockParam

from app.domain.errors import LLMUnavailable
from app.domain.usage import TokenUsage
from app.llm.config import is_blocked_model
from app.llm.provider import UNREACHABLE, HealthStatus

logger = logging.getLogger(__name__)


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str, model: str, *, timeout: float, max_retries: int) -> None:
        if is_blocked_model(model):
            raise ValueError(f"Model '{model}' is blocked in this app")
        self.model = model
        self._client = AsyncAnthropic(api_key=api_key, timeout=timeout, max_retries=max_retries)

    async def complete_json(
        self, system: str, user: str, *, cache_system: bool = False
    ) -> tuple[str, TokenUsage]:
        # Caching the system prompt pays off when many calls share it (batch scoring).
        system_param: str | list[TextBlockParam] = (
            [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
            if cache_system
            else system
        )
        try:
            message = await self._client.messages.create(
                model=self.model,
                max_tokens=16000,
                system=system_param,
                messages=[{"role": "user", "content": user}],
            )
        except AnthropicError as e:
            logger.error(
                "LLM call failed: %s (provider=%s, model=%s)", type(e).__name__, self.name, self.model
            )
            # from None: the SDK error can quote the response body, which may echo the prompt
            raise LLMUnavailable(UNREACHABLE) from None

        # Current Claude models think by default, so the reply can start with a "thinking" block;
        # only the text blocks hold the JSON. No temperature: current models reject non-default
        # sampling values (400), and thinking uses max_tokens too.
        text = "".join(b.text for b in message.content if b.type == "text")
        u = message.usage
        usage = TokenUsage(
            u.input_tokens,
            u.output_tokens,
            u.cache_creation_input_tokens or 0,
            u.cache_read_input_tokens or 0,
        )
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
