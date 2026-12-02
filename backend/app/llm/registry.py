"""Holds the active LLM configuration and the provider built from it. One per app (app.state.llm)."""

import logging
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.domain.errors import LLMUnavailable, StorageError
from app.llm.anthropic_provider import AnthropicProvider
from app.llm.config import LLMConfig
from app.llm.openai_provider import OpenAICompatibleProvider
from app.llm.provider import HealthStatus, LLMProvider

logger = logging.getLogger(__name__)

NO_PROVIDER = "No AI provider is configured. Add an API key in Settings."
SAVE_FAILED = "Could not save settings"


class LLMRegistry:
    def __init__(self, settings: Settings, saved_path: Path) -> None:
        """`saved_path`: settings saved from the app's Settings dialog. Plain text, like a .env
        file (it's a local single-user tool); they win over the environment defaults."""
        self._settings = settings
        self._saved_path = saved_path
        self._override: LLMProvider | None = None
        config = self._load_saved() or LLMConfig.model_validate(
            {
                "provider": settings.LLM_PROVIDER,
                "model": settings.LLM_MODEL,
                "base_url": settings.LLM_BASE_URL,
                "api_key": settings.ANTHROPIC_API_KEY,
            }
        )
        self._config = config
        self._provider = self._build(config)

    @property
    def config(self) -> LLMConfig:
        return self._config

    @property
    def provider(self) -> LLMProvider:
        provider = self._override or self._provider
        if provider is None:
            raise LLMUnavailable(NO_PROVIDER)
        return provider

    @property
    def audit_stamp(self) -> str:
        """Which provider and model scored something, e.g. "anthropic:claude-sonnet-5-5"."""
        p = self._override or self._provider
        provider, model = (p.name, p.model) if p else (self._config.provider, self._config.model)
        return f"{provider}:{model}"

    def public_config(self) -> dict[str, Any]:
        c = self._config
        return {
            "provider": c.provider,
            "model": c.model,
            "base_url": c.base_url,
            "api_key": "***" if c.api_key else None,
        }

    def configure(self, cfg: LLMConfig) -> None:
        """Switch provider/model at runtime and remember it across restarts."""
        cfg = cfg.model_copy(update={"api_key": self._key_for(cfg.provider, cfg.api_key)})
        provider = self._build(cfg)
        try:
            self._saved_path.parent.mkdir(parents=True, exist_ok=True)
            self._saved_path.write_text(cfg.model_dump_json(), encoding="utf-8")
        except OSError as e:  # the active settings stay as they were
            logger.error("Could not save %s: %s", self._saved_path.name, type(e).__name__)
            raise StorageError(SAVE_FAILED) from None
        self._config, self._provider = cfg, provider
        logger.info("LLM reconfigured: provider=%s model=%s", cfg.provider, cfg.model)

    def probe(self, provider: str, base_url: str | None) -> LLMProvider | None:
        """A throwaway provider for listing another provider's models. Never saved.

        `base_url` comes from the request: a stored key is sent only to the URL it was saved
        with, never to one a caller names (that would hand the key to any server)."""
        url = base_url or self._config.base_url
        key = self._key_for(provider, None)
        if provider == "openai" and not _same_url(url, self._config.base_url):
            key = None
        cfg = LLMConfig.model_validate(
            {"provider": provider, "model": self._config.model, "base_url": url, "api_key": key}
        )
        return self._build(cfg)

    def override(self, p: LLMProvider | None) -> None:
        """Tests only: answer every call with `p` (None removes the override)."""
        self._override = p

    async def list_models(self) -> list[str]:
        """The active provider's models; none when no provider is configured."""
        try:
            provider = self.provider
        except LLMUnavailable:
            return []
        return await provider.list_models()

    async def health(self) -> HealthStatus:
        try:
            provider = self.provider
        except LLMUnavailable:
            return HealthStatus(
                status="offline", provider=self._config.provider, error="Client not initialized"
            )
        return await provider.health()

    def _key_for(self, provider: str, api_key: str | None) -> str | None:
        """Blank key = keep the current one. Never reuse a key across providers
        (that would send an Anthropic key to an arbitrary OpenAI-compatible URL)."""
        if api_key:
            return api_key
        if provider == self._config.provider and self._config.api_key:
            return self._config.api_key
        if provider == "anthropic":
            return self._settings.ANTHROPIC_API_KEY
        return None

    def _build(self, cfg: LLMConfig) -> LLMProvider | None:
        timeout, retries = self._settings.LLM_TIMEOUT_SECONDS, self._settings.LLM_MAX_RETRIES
        if cfg.provider == "anthropic":
            if not cfg.api_key:
                logger.info("No Anthropic API key yet; the app asks for one on first run.")
                return None
            return AnthropicProvider(cfg.api_key, cfg.model, timeout=timeout, max_retries=retries)
        if not cfg.base_url:
            logger.warning("No base URL set for the openai provider.")
            return None
        return OpenAICompatibleProvider(
            cfg.base_url, cfg.api_key, cfg.model, timeout=timeout, max_retries=retries
        )

    def _load_saved(self) -> LLMConfig | None:
        try:
            return LLMConfig.model_validate_json(self._saved_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except Exception as e:
            logger.warning("Ignoring unreadable %s: %s", self._saved_path.name, type(e).__name__)
            return None


def _same_url(a: str | None, b: str | None) -> bool:
    return a is not None and b is not None and a.rstrip("/") == b.rstrip("/")
