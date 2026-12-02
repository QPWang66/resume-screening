"""The LLM settings dialog: provider, model, key; model lists; provider health."""

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_llm
from app.domain.errors import LLMUnavailable
from app.llm.config import LLMConfig
from app.llm.registry import LLMRegistry

router = APIRouter(prefix="/config", tags=["config"])


@router.get("/llm", response_model=dict)
def get_llm_config(llm: LLMRegistry = Depends(get_llm)) -> dict[str, Any]:
    """Current LLM configuration (the key masked)."""
    return llm.public_config()


@router.post("/llm", response_model=dict)
def update_llm_config(config: LLMConfig, llm: LLMRegistry = Depends(get_llm)) -> dict[str, Any]:
    """Update LLM configuration (remembered across restarts)."""
    try:
        llm.configure(config)
        return llm.public_config()
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/llm/models", response_model=list[str])
async def list_llm_models(
    provider: Literal["openai", "anthropic"] | None = None,
    base_url: str | None = None,
    llm: LLMRegistry = Depends(get_llm),
) -> list[str]:
    """List models for the given provider (defaults to the active one), without saving anything."""
    if not provider:
        try:
            return await llm.provider.list_models()
        except LLMUnavailable:
            return []
    probe = llm.probe(provider, base_url)
    return await probe.list_models() if probe else []


@router.get("/llm/status", response_model=dict)
async def get_llm_status(llm: LLMRegistry = Depends(get_llm)) -> dict[str, Any]:
    """Check LLM provider health status."""
    return (await llm.health()).model_dump(exclude_none=True)
