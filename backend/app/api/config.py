import copy
from typing import Literal

from fastapi import APIRouter, HTTPException

from app.config import settings
from app.schemas.config import LLMConfig
from app.services.llm.client import llm_client, save_config

router = APIRouter(prefix="/config", tags=["config"])


def _key_for(provider: str, api_key: str | None) -> str | None:
    """Blank key = keep the current one. Never reuse a key across providers
    (that would send an Anthropic key to an arbitrary OpenAI-compatible URL)."""
    if api_key:
        return api_key
    if provider == llm_client.provider and llm_client.api_key:
        return llm_client.api_key
    if provider == "anthropic":
        return settings.ANTHROPIC_API_KEY
    return None


@router.get("/llm", response_model=dict)
async def get_llm_config():
    """Get current LLM configuration."""
    return llm_client.get_config()


@router.post("/llm", response_model=dict)
async def update_llm_config(config: LLMConfig):
    """Update LLM configuration."""
    try:
        config.api_key = _key_for(config.provider, config.api_key)
        llm_client.configure(config)
        save_config(config)  # remembered across restarts
        return llm_client.get_config()
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/llm/models", response_model=list[str])
async def list_llm_models(
    provider: Literal["openai", "anthropic"] | None = None, base_url: str | None = None
):
    """List models for the given provider (defaults to the active one), without saving anything."""
    if not provider:
        return await llm_client.list_models()
    probe = copy.copy(llm_client)
    probe.configure(
        LLMConfig(
            provider=provider,
            model=llm_client.model,
            base_url=base_url or llm_client.base_url,
            api_key=_key_for(provider, None),
        )
    )
    return await probe.list_models()


@router.get("/llm/status", response_model=dict)
async def get_llm_status():
    """Check LLM provider health status."""
    return await llm_client.check_health()
