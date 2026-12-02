"""Liveness, and whether the configured LLM provider answers."""

from typing import Any

from fastapi import APIRouter, Depends

from app.api.deps import get_llm
from app.llm.registry import LLMRegistry

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/status/llm")
async def llm_status(llm: LLMRegistry = Depends(get_llm)) -> dict[str, Any]:
    return (await llm.health()).model_dump(exclude_none=True)
