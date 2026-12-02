"""Liveness, and whether the configured LLM provider answers."""

from fastapi import APIRouter, Depends

from app.api.deps import get_llm
from app.api.schemas import Health
from app.llm.provider import HealthStatus
from app.llm.registry import LLMRegistry

router = APIRouter(tags=["health"])


@router.get("/health", response_model=Health)
def health_check() -> Health:
    return Health()


@router.get("/status/llm", response_model=HealthStatus, response_model_exclude_none=True)
async def llm_status(llm: LLMRegistry = Depends(get_llm)) -> HealthStatus:
    return await llm.health()
