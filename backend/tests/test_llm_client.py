"""The LLM client must never log raw model output (it can echo resume text)."""
import asyncio
import logging
from types import SimpleNamespace

import pytest

from app.services.llm.client import LLMClient


def _client_returning(text):
    async def create(**kw):
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
            usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1),
        )
    c = object.__new__(LLMClient)  # skip __init__: no real provider setup
    c.provider, c.model, c.base_url, c.api_key = "openai", "test-model", None, None
    c.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    return c


def test_parse_failure_does_not_log_raw_output(caplog):
    c = _client_returning("Here you go: SECRET-RESUME-TEXT, not json {")
    caplog.set_level(logging.DEBUG)
    with pytest.raises(ValueError):
        asyncio.run(c.generate_json(system="s", user="u"))
    assert "SECRET-RESUME-TEXT" not in caplog.text
    assert "openai" in caplog.text and "test-model" in caplog.text
