"""The LLM settings dialog: provider, model, key; model lists; provider health."""

from typing import Literal

from fastapi import APIRouter, Depends

from app.api.deps import get_llm
from app.api.schemas import LLMPublicConfig
from app.domain.errors import LLMUnavailable
from app.llm.config import LLMConfig
from app.llm.provider import HealthStatus
from app.llm.registry import LLMRegistry

router = APIRouter(prefix="/config", tags=["config"])


@router.get("/llm", response_model=LLMPublicConfig)
def get_llm_config(llm: LLMRegistry = Depends(get_llm)) -> LLMPublicConfig:
    """Current LLM configuration (the key masked)."""
    return LLMPublicConfig.model_validate(llm.public_config())


@router.post("/llm", response_model=LLMPublicConfig)
def update_llm_config(config: LLMConfig, llm: LLMRegistry = Depends(get_llm)) -> LLMPublicConfig:
    """Update LLM configuration (remembered across restarts)."""
    llm.configure(config)
    return LLMPublicConfig.model_validate(llm.public_config())


@router.get("/llm/models", response_model=list[str])
async def list_llm_models(
    provider: Literal["openai", "anthropic"] | None = None,
    base_url: str | None = None,
    llm: LLMRegistry = Depends(get_llm),
) -> list[str]:
    """List models for the given provider (defaults to the active one), without saving anything.
    A stored key goes only to the base URL it was saved with."""
    if not provider:
        try:
            return await llm.provider.list_models()
        except LLMUnavailable:
            return []
    probe = llm.probe(provider, base_url)
    return await probe.list_models() if probe else []


@router.get("/llm/status", response_model=HealthStatus, response_model_exclude_none=True)
async def get_llm_status(llm: LLMRegistry = Depends(get_llm)) -> HealthStatus:
    """Check LLM provider health status."""
    return await llm.health()
