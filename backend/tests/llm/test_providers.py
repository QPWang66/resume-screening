"""Provider adapters, driven through stub SDK clients: no network, no real model."""

import asyncio
import copy
import functools
import logging
from types import SimpleNamespace

import anthropic
import httpx
import openai
import pytest

from app.domain.errors import LLMUnavailable
from app.domain.usage import TokenUsage
from app.llm.anthropic_provider import AnthropicProvider
from app.llm.openai_provider import OpenAICompatibleProvider
from app.llm.provider import HealthStatus, LLMProvider

UNREACHABLE = "The AI service could not be reached. Check the API key and model in Settings."
_REQUEST = httpx.Request("POST", "https://llm.invalid/v1")


# Building a real SDK client loads the CA bundle (about a second here), so build each kind once
# and give every test a shallow copy with a stub client swapped in.
@functools.cache
def _built(kind: str):
    if kind == "anthropic":
        return AnthropicProvider("sk-ant-test", "claude-sonnet-5-5", timeout=5, max_retries=0)
    return OpenAICompatibleProvider("http://localhost:11434/v1", None, "llama3", timeout=5, max_retries=0)


def _anthropic(create=None, models=None) -> AnthropicProvider:
    p = copy.copy(_built("anthropic"))
    p._client = SimpleNamespace(messages=SimpleNamespace(create=create), models=SimpleNamespace(list=models))
    return p


def _openai(create=None, models=None) -> OpenAICompatibleProvider:
    p = copy.copy(_built("openai"))
    p._client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create)),
        models=SimpleNamespace(list=models),
    )
    return p


def _anthropic_reply(blocks, sent):
    async def create(**kw):
        sent.append(kw)
        return SimpleNamespace(
            content=blocks,
            usage=SimpleNamespace(
                input_tokens=7, output_tokens=3, cache_creation_input_tokens=2, cache_read_input_tokens=None
            ),
        )

    return create


def _models(*ids):
    async def list_():
        return SimpleNamespace(data=[SimpleNamespace(id=i) for i in ids])

    return list_


def test_adapters_satisfy_the_protocol():
    providers: list[LLMProvider] = [_anthropic(), _openai()]
    assert [(p.name, p.model) for p in providers] == [
        ("anthropic", "claude-sonnet-5-5"),
        ("openai", "llama3"),
    ]


@pytest.mark.parametrize("cache_system", [True, False])
def test_anthropic_cache_control_only_when_asked(cache_system):
    sent = []
    p = _anthropic(_anthropic_reply([SimpleNamespace(type="text", text="{}")], sent))
    asyncio.run(p.complete_json("SYS", "USER", cache_system=cache_system))
    if cache_system:
        assert sent[0]["system"] == [{"type": "text", "text": "SYS", "cache_control": {"type": "ephemeral"}}]
    else:
        assert sent[0]["system"] == "SYS"
    assert sent[0]["messages"] == [{"role": "user", "content": "USER"}]


def test_anthropic_reads_only_text_blocks_and_sends_no_temperature():
    # Current Claude models think by default (first block is "thinking") and reject temperature.
    sent = []
    blocks = [
        SimpleNamespace(type="thinking", thinking="private reasoning"),
        SimpleNamespace(type="text", text='{"ok": '),
        SimpleNamespace(type="text", text="true}"),
    ]
    text, usage = asyncio.run(_anthropic(_anthropic_reply(blocks, sent)).complete_json("s", "u"))
    assert text == '{"ok": true}'
    assert usage == TokenUsage(7, 3, 2, 0)
    assert "temperature" not in sent[0]
    assert sent[0]["max_tokens"] >= 16000
    assert sent[0]["model"] == "claude-sonnet-5-5"


def test_anthropic_sdk_error_becomes_llm_unavailable(caplog):
    async def create(**kw):
        raise anthropic.APIConnectionError(request=_REQUEST)

    caplog.set_level(logging.DEBUG)
    with pytest.raises(LLMUnavailable) as exc:
        asyncio.run(_anthropic(create).complete_json("s", "SECRET-RESUME-TEXT"))
    assert exc.value.message == UNREACHABLE
    assert exc.value.__cause__ is None and exc.value.__suppress_context__  # the SDK error stays out
    assert "SECRET-RESUME-TEXT" not in caplog.text


def test_openai_sends_json_mode_and_maps_usage():
    sent = []

    async def create(**kw):
        sent.append(kw)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content='{"a": 1}'))],
            usage=SimpleNamespace(prompt_tokens=4, completion_tokens=2),
        )

    text, usage = asyncio.run(_openai(create).complete_json("s", "u", cache_system=True))
    assert text == '{"a": 1}'
    assert usage == TokenUsage(4, 2)
    assert sent[0]["response_format"] == {"type": "json_object"}
    assert sent[0]["temperature"] == 0
    assert sent[0]["messages"] == [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]


def test_openai_missing_usage_and_content_are_zero_and_empty():
    async def create(**kw):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=None))], usage=None)

    assert asyncio.run(_openai(create).complete_json("s", "u")) == ("", TokenUsage.ZERO)


def test_openai_sdk_error_becomes_llm_unavailable():
    async def create(**kw):
        raise openai.APITimeoutError(request=_REQUEST)

    with pytest.raises(LLMUnavailable) as exc:
        asyncio.run(_openai(create).complete_json("s", "u"))
    assert exc.value.message == UNREACHABLE
    assert exc.value.__cause__ is None and exc.value.__suppress_context__


@pytest.mark.parametrize("make", [_anthropic, _openai])
def test_list_models_filters_blocked_models(make):
    p = make(models=_models("claude-sonnet-5-5", "claude-fable-5-2", "llama3"))
    assert asyncio.run(p.list_models()) == ["claude-sonnet-5-5", "llama3"]


@pytest.mark.parametrize("make", [_anthropic, _openai])
def test_list_models_failure_is_empty(make):
    async def down():
        raise RuntimeError("offline")

    assert asyncio.run(make(models=down).list_models()) == []


def test_health_online_and_offline():
    p = _anthropic(models=_models("claude-sonnet-5-5"))
    assert asyncio.run(p.health()) == HealthStatus(
        status="online", provider="anthropic", model="claude-sonnet-5-5"
    )

    async def unauthorised():
        raise RuntimeError("Error code: 401 authentication_error")

    down = asyncio.run(_openai(models=unauthorised).health())
    assert (down.status, down.provider, down.error) == (
        "offline",
        "openai",
        "Error code: 401 authentication_error",
    )


def test_blocked_model_cannot_build_a_provider():
    with pytest.raises(ValueError, match="blocked"):
        AnthropicProvider("k", "claude-fable-5-2", timeout=5, max_retries=0)
    with pytest.raises(ValueError, match="blocked"):
        OpenAICompatibleProvider("http://x", None, "fable-local", timeout=5, max_retries=0)


def test_sdk_clients_get_timeout_and_retries():
    a = AnthropicProvider("k", "claude-sonnet-5-5", timeout=12.5, max_retries=4)
    o = OpenAICompatibleProvider("http://localhost:1/v1", None, "llama3", timeout=12.5, max_retries=4)
    for p in (a, o):
        assert p._client.timeout == 12.5
        assert p._client.max_retries == 4
    assert o._client.api_key == "ollama"  # local servers ignore the key, but the SDK needs one
