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


def _anthropic_client_returning(blocks, sent):
    async def create(**kw):
        sent.append(kw)
        return SimpleNamespace(
            content=blocks,
            usage=SimpleNamespace(
                input_tokens=1, output_tokens=1, cache_creation_input_tokens=0, cache_read_input_tokens=0
            ),
        )

    c = object.__new__(LLMClient)
    c.provider, c.model, c.base_url, c.api_key = "anthropic", "claude-sonnet-5-5", None, None
    c.client = SimpleNamespace(messages=SimpleNamespace(create=create))
    return c


@pytest.mark.parametrize("use_cache", [True, False])
def test_anthropic_skips_thinking_and_sends_no_temperature(use_cache):
    # Current Claude models think by default (first block is "thinking") and reject temperature.
    sent = []
    blocks = [
        SimpleNamespace(type="thinking", thinking=""),
        SimpleNamespace(type="text", text='{"ok": true}'),
    ]
    c = _anthropic_client_returning(blocks, sent)
    result, _usage = asyncio.run(c.generate_json(system="s", user="u", use_cache=use_cache))
    assert result == {"ok": True}
    assert "temperature" not in sent[0]
    assert sent[0]["max_tokens"] >= 16000
