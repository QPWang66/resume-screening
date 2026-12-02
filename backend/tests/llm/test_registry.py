import asyncio
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.domain.errors import LLMUnavailable, StorageError
from app.llm.anthropic_provider import AnthropicProvider
from app.llm.config import LLMConfig
from app.llm.openai_provider import OpenAICompatibleProvider
from app.llm.registry import LLMRegistry

NO_PROVIDER = "No AI provider is configured. Add an API key in Settings."


@pytest.fixture(autouse=True)
def _stub_sdk_clients(monkeypatch):
    """The registry only decides which provider to build and with what; a stub SDK client records
    the constructor arguments (a real one loads the CA bundle, which is slow on some machines)."""

    def stub(**kw):
        return SimpleNamespace(**kw)

    monkeypatch.setattr("app.llm.anthropic_provider.AsyncAnthropic", stub)
    monkeypatch.setattr("app.llm.openai_provider.AsyncOpenAI", stub)


def _settings(**overrides) -> Settings:
    values = {
        "ANTHROPIC_API_KEY": None,
        "LLM_PROVIDER": "anthropic",
        "LLM_MODEL": "claude-sonnet-5-5",
        "LLM_BASE_URL": "http://localhost:11434/v1",
        "LLM_TIMEOUT_SECONDS": 7,
        "LLM_MAX_RETRIES": 1,
    }
    return Settings(_env_file=None, **{**values, **overrides})  # never the developer's .env


def test_registry_never_reuses_key_across_providers(tmp_path):
    path = tmp_path / "llm_settings.json"
    reg = LLMRegistry(_settings(ANTHROPIC_API_KEY="env-key"), path)
    reg.configure(LLMConfig(provider="anthropic", model="claude-sonnet-5-5", api_key="sk-ant-user"))
    reg.configure(LLMConfig(provider="anthropic", model="claude-opus-5-5"))  # blank key = keep it
    assert reg.config.api_key == "sk-ant-user"

    # Probing another provider must not send the Anthropic key to an arbitrary URL, nor save anything
    saved = path.read_text(encoding="utf-8")
    probe = reg.probe("openai", "http://elsewhere.invalid/v1")
    assert isinstance(probe, OpenAICompatibleProvider)
    assert probe._client.api_key == "ollama"
    assert probe._client.base_url == "http://elsewhere.invalid/v1"
    assert path.read_text(encoding="utf-8") == saved
    assert reg.config.provider == "anthropic"

    reg.configure(LLMConfig(provider="openai", model="llama3", base_url="http://elsewhere.invalid/v1"))
    assert reg.config.api_key is None
    reg.configure(LLMConfig(provider="openai", model="llama3", base_url="http://x/v1", api_key="sk-oa"))
    reg.configure(LLMConfig(provider="anthropic", model="claude-sonnet-5-5"))
    assert reg.config.api_key == "env-key"  # from settings, never the OpenAI key


def test_registry_persists_and_masks(tmp_path):
    path = tmp_path / "data" / "llm_settings.json"
    s = _settings()
    reg = LLMRegistry(s, path)
    reg.configure(LLMConfig(provider="anthropic", model="claude-sonnet-5-5", api_key="sk-ant-test"))

    assert LLMConfig.model_validate_json(path.read_text(encoding="utf-8")).api_key == "sk-ant-test"
    assert reg.public_config() == {
        "provider": "anthropic",
        "model": "claude-sonnet-5-5",
        "base_url": None,
        "api_key": "***",
    }
    provider = reg.provider
    assert isinstance(provider, AnthropicProvider)
    assert (provider._client.timeout, provider._client.max_retries) == (7, 1)
    assert reg.audit_stamp == "anthropic:claude-sonnet-5-5"

    # Saved settings win over the environment on the next start
    assert LLMRegistry(s, path).config.api_key == "sk-ant-test"
    path.write_text("not json", encoding="utf-8")
    assert LLMRegistry(s, path).config.api_key is None  # a broken file falls back to the defaults


def test_registry_without_key_raises_llm_unavailable(tmp_path):
    reg = LLMRegistry(_settings(), tmp_path / "llm_settings.json")
    with pytest.raises(LLMUnavailable) as exc:
        _ = reg.provider
    assert exc.value.message == NO_PROVIDER
    assert reg.public_config()["api_key"] is None
    assert reg.probe("anthropic", None) is None

    health = asyncio.run(reg.health())
    assert (health.status, health.provider) == ("offline", "anthropic")

    reg.configure(LLMConfig(provider="openai", model="llama3", base_url=None))
    with pytest.raises(LLMUnavailable):
        _ = reg.provider


def test_override_wins_and_clears(tmp_path, fake_provider):
    reg = LLMRegistry(_settings(), tmp_path / "llm_settings.json")
    fake = fake_provider([], name="anthropic", model="test-model")
    reg.override(fake)
    assert reg.provider is fake
    assert reg.audit_stamp == "anthropic:test-model"
    reg.override(None)
    with pytest.raises(LLMUnavailable):
        _ = reg.provider


def test_blocked_model_rejected():
    with pytest.raises(ValidationError):
        LLMConfig(provider="anthropic", model="claude-fable-5-2")


def test_pasted_api_key_is_trimmed():
    assert LLMConfig(provider="anthropic", model="m", api_key="  sk-ant-x\n").api_key == "sk-ant-x"
    assert LLMConfig(provider="anthropic", model="m", api_key="   ").api_key is None


def test_failed_save_is_a_clean_error_and_changes_nothing(tmp_path):
    path = tmp_path / "llm_settings.json"
    path.mkdir()  # a folder where the file should go: writing it fails
    reg = LLMRegistry(_settings(), path)
    before = reg.public_config()
    with pytest.raises(StorageError, match=r"^Could not save settings$"):
        reg.configure(LLMConfig(provider="openai", model="llama3", base_url="http://localhost:11434/v1"))
    assert reg.public_config() == before
