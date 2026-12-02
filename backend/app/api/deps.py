"""FastAPI dependencies shared by the routers."""

from typing import cast

from fastapi import Request

from app.llm.registry import LLMRegistry


def get_llm(request: Request) -> LLMRegistry:
    return cast(LLMRegistry, request.app.state.llm)
