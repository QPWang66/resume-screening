import os
from pathlib import Path
from anthropic import AsyncAnthropic
from openai import AsyncOpenAI
from app.config import settings
import json
import logging

logger = logging.getLogger(__name__)

from app.schemas.config import LLMConfig, is_blocked_model

# Settings saved from the app's Settings dialog, next to the database (data/ is never committed).
# Plain text, like a .env file: it's a local single-user tool.
SAVED_CONFIG = Path(settings.UPLOAD_DIR).parent / "llm_settings.json"


def load_saved_config() -> LLMConfig | None:
    try:
        return LLMConfig.model_validate_json(SAVED_CONFIG.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except Exception as e:
        logger.warning(f"Ignoring unreadable {SAVED_CONFIG.name}: {type(e).__name__}")
        return None


def save_config(config: LLMConfig) -> None:
    SAVED_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    SAVED_CONFIG.write_text(config.model_dump_json(), encoding="utf-8")


class LLMClient:
    def __init__(self):
        # Settings saved in the app win over .env / environment defaults
        initial_config = load_saved_config() or LLMConfig(
            provider=settings.LLM_PROVIDER,
            model=settings.LLM_MODEL,
            base_url=settings.LLM_BASE_URL,
            api_key=settings.ANTHROPIC_API_KEY
        )
        self.configure(initial_config)

    def configure(self, config: LLMConfig):
        """Reconfigures the LLM client at runtime."""
        self.provider = config.provider
        self.model = config.model
        self.base_url = config.base_url
        self.api_key = config.api_key
        self.client = None # Reset client
        
        logger.info(f"Reconfiguring LLM Client: Provider={self.provider}, Model={self.model}")

        if self.provider == "anthropic":
            if not self.api_key:
                logger.info("No Anthropic API key yet; the app asks for one on first run.")
            else:
                self.client = AsyncAnthropic(api_key=self.api_key)
        
        elif self.provider == "openai":
            # For Ollama or other local LLMs
            if not self.base_url:
                logger.warning("LLM_BASE_URL not set for openai provider.")
            else:
                # API key is required by client but can be dummy for Ollama
                key = self.api_key or "ollama"
                self.client = AsyncOpenAI(base_url=self.base_url, api_key=key)

    def get_config(self) -> dict:
        """Returns the current configuration (masking API key)."""
        return {
            "provider": self.provider,
            "model": self.model,
            "base_url": self.base_url,
            "api_key": "***" if self.api_key else None
        }

    async def list_models(self) -> list[str]:
        """Lists available models if supported by the provider."""
        if not self.client:
            return []
            
        try:
            # Both SDKs expose models.list(), so the list is never stale
            response = await self.client.models.list()
            return [m.id for m in response.data if not is_blocked_model(m.id)]
        except Exception as e:
            logger.error(f"Failed to list models: {e}")
            return []
        
        return []

    async def check_health(self) -> dict:
        """Pings the LLM provider to ensure connectivity."""
        if not self.client:
            return {"status": "offline", "provider": self.provider, "error": "Client not initialized"}
        
        target_model = self.model
        try:
            # Listing models is free and verifies connectivity + API key
            await self.client.models.list()
            return {"status": "online", "provider": self.provider, "model": target_model}
        except Exception as e:
            return {"status": "offline", "provider": self.provider, "error": str(e)}

    async def generate_json(
        self,
        system: str,
        user: str,
        model: str = None,
        use_cache: bool = False
    ) -> tuple[dict, dict]:
        """
        Generate JSON response from LLM.

        Args:
            system: System prompt
            user: User prompt
            model: Optional model override
            use_cache: Enable prompt caching for Anthropic (caches system prompt)

        Returns:
            tuple: (parsed_json_response, usage_dict)
            usage_dict contains: input_tokens, output_tokens, model,
                                 cache_creation_input_tokens, cache_read_input_tokens
        """
        if not self.client:
            raise ValueError(f"LLM Client ({self.provider}) not initialized properly.")

        target_model = model or self.model
        if is_blocked_model(target_model):
            raise ValueError(f"Model '{target_model}' is blocked in this app")
        usage = {
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
            "model": target_model
        }

        try:
            if self.provider == "anthropic":
                # All current Claude models support prompt caching
                if use_cache:
                    # Use prompt caching - cache the system prompt
                    message = await self.client.messages.create(
                        model=target_model,
                        max_tokens=16000,
                        system=[
                            {
                                "type": "text",
                                "text": system,
                                "cache_control": {"type": "ephemeral"}
                            }
                        ],
                        messages=[
                            {"role": "user", "content": user}
                        ]
                    )
                else:
                    # Standard call without caching
                    message = await self.client.messages.create(
                        model=target_model,
                        max_tokens=16000,
                        system=system,
                        messages=[
                            {"role": "user", "content": user}
                        ]
                    )

                # Current Claude models think by default, so the reply can start with a
                # "thinking" block; only the text blocks hold the JSON. No temperature: current
                # models reject non-default sampling values (400), and thinking uses max_tokens too.
                content = "".join(b.text for b in message.content if getattr(b, "type", None) == "text")
                usage = {
                    "input_tokens": message.usage.input_tokens,
                    "output_tokens": message.usage.output_tokens,
                    "cache_creation_input_tokens": getattr(message.usage, 'cache_creation_input_tokens', 0) or 0,
                    "cache_read_input_tokens": getattr(message.usage, 'cache_read_input_tokens', 0) or 0,
                    "model": target_model
                }

            elif self.provider == "openai":
                response = await self.client.chat.completions.create(
                    model=target_model,
                    messages=[
                        {"role": "system", "content": system},
                        {"role": "user", "content": user}
                    ],
                    temperature=0,
                    response_format={"type": "json_object"}
                )
                content = response.choices[0].message.content
                usage = {
                    "input_tokens": response.usage.prompt_tokens if response.usage else 0,
                    "output_tokens": response.usage.completion_tokens if response.usage else 0,
                    "cache_creation_input_tokens": 0,  # Not supported by OpenAI/Ollama
                    "cache_read_input_tokens": 0,
                    "model": target_model
                }

            # Extract JSON from response if needed (Ollama json_object mode usually returns raw JSON)
            # But just in case of markdown wrapping:
            if "```json" in content:
                content = content.split("```json")[1].split("```")[0]
            elif "```" in content:
                content = content.split("```")[1].split("```")[0]

            return json.loads(content.strip()), usage

        except json.JSONDecodeError as e:
            # Never log the raw output: it can echo resume text (personal data)
            logger.error(
                f"LLM JSON parse error: {type(e).__name__} "
                f"(provider={self.provider}, model={target_model}, raw_length={len(content) if content else 0})"
            )
            raise ValueError(f"Failed to parse LLM response as JSON: {type(e).__name__}")
        except Exception as e:
            logger.error(f"LLM Error ({self.provider}): {e}")
            raise e

llm_client = LLMClient()
