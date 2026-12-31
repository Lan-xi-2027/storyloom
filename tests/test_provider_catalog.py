"""Provider preset catalog and model-list helper tests."""

import asyncio

import pytest

from storyloom.config import LLM_PRESETS, LLMConfig, StoryConfig
from storyloom.providers.errors import ProviderFailure
from storyloom.providers.llm import catalog


def test_catalog_matches_config_presets_and_categories():
    entries = catalog.preset_entries()
    assert {entry["key"] for entry in entries} == set(LLM_PRESETS)
    assert len(entries) == len(LLM_PRESETS)
    for entry in entries:
        assert {
            "key",
            "label",
            "category",
            "provider",
            "base_url",
            "chat_path",
            "suggested_models",
            "requires_key",
        } <= set(entry)
        assert entry["label"]["en"]
        assert entry["label"]["zh"]
        assert entry["category"] in {"commercial", "local", "custom"}
        assert entry["base_url"] == LLM_PRESETS[entry["key"]]
        assert entry["provider"] in {"openai_compatible", "anthropic"}
        assert isinstance(entry["suggested_models"], list)
        assert isinstance(entry["requires_key"], bool)
    commercial = {entry["key"] for entry in catalog.preset_entries("commercial")}
    assert {"openai", "deepseek", "moonshot", "siliconflow", "dashscope", "zhipu"} <= commercial
    assert "anthropic" in commercial
    local = {entry["key"] for entry in catalog.preset_entries("local")}
    assert local == {"ollama", "llamacpp", "lmstudio"}
    for entry in catalog.preset_entries("local"):
        assert entry["requires_key"] is False
    custom = catalog.preset_entries("custom")
    assert [entry["key"] for entry in custom] == ["custom"]
    assert catalog.preset_for("anthropic")["provider"] == "anthropic"
    assert catalog.preset_for("custom")["base_url"] == ""
    assert catalog.preset_for("zhipu")["chat_path"] == "/chat/completions"
    assert catalog.preset_for("deepseek")["chat_path"] == "/v1/chat/completions"


def test_preset_entries_are_copies_and_unknown_preset_rejected():
    first = catalog.preset_entries()
    first[0]["label"]["en"] = "changed"
    assert catalog.preset_entries()[0]["label"]["en"] != "changed"
    with pytest.raises(ValueError, match="Unknown provider preset"):
        catalog.preset_for("nope")
    with pytest.raises(ValueError, match="Unknown provider preset"):
        catalog.apply_preset({}, "nope")


def test_apply_preset_updates_provider_keys_and_validates():
    base = {"model": "deepseek-chat", "timeout_seconds": 120, "extra_headers": {}}
    updated = catalog.apply_preset(base, "deepseek")
    assert updated["preset"] == "deepseek"
    assert updated["provider"] == "openai_compatible"
    assert updated["base_url"] == LLM_PRESETS["deepseek"]
    assert updated["chat_path"] == "/v1/chat/completions"
    assert updated["model"] == "deepseek-chat"
    assert LLMConfig.model_validate(updated).resolved_base_url == LLM_PRESETS["deepseek"]

    anthropic = catalog.apply_preset(
        LLMConfig(provider="openai_compatible", model="claude-model"), "anthropic"
    )
    validated = LLMConfig.model_validate(anthropic)
    assert validated.provider == "anthropic"
    assert validated.resolved_base_url == "https://api.anthropic.com"
    assert StoryConfig(llm=validated).llm.provider == "anthropic"

    zhipu = LLMConfig.model_validate(catalog.apply_preset({"model": "glm-4-plus"}, "zhipu"))
    assert zhipu.resolved_base_url == "https://open.bigmodel.cn/api/paas/v4"
    assert zhipu.resolved_chat_path == "/chat/completions"


def test_anthropic_config_defaults_to_anthropic_base_url():
    config = LLMConfig(provider="anthropic", preset="custom", model="claude-model")
    assert config.resolved_base_url == "https://api.anthropic.com"


def test_fetch_models_demo_returns_sorted_unique_ids():
    models = asyncio.run(catalog.fetch_models(LLMConfig(provider="demo", model="local-demo")))
    assert models == ["local-demo"]


class _FakeProvider:
    def __init__(self, models=None, error=None):
        self._models = models or []
        self._error = error

    async def list_models(self):
        if self._error is not None:
            raise self._error
        return self._models


def test_fetch_models_deduplicates_and_sorts(monkeypatch):
    fake = _FakeProvider(["b", "a", "b", " ", "c"])
    monkeypatch.setattr(catalog, "create_llm", lambda config: fake)
    assert asyncio.run(catalog.fetch_models(LLMConfig(provider="demo"))) == ["a", "b", "c"]


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (ProviderFailure("auth", 401), "authentication failed"),
        (ProviderFailure("timeout"), "timed out"),
        (ProviderFailure("connection"), "could not connect"),
        (ProviderFailure("not_found", 404), "model list endpoint"),
        (ProviderFailure("rate_limit", 429), "rate-limited"),
        (ProviderFailure("http", 500), "HTTP 500"),
        (ProviderFailure("response"), "unreadable response"),
    ],
)
def test_fetch_models_reports_readable_provider_failure(monkeypatch, failure, message):
    fake = _FakeProvider(error=failure)
    monkeypatch.setattr(catalog, "create_llm", lambda config: fake)
    with pytest.raises(ValueError, match=message):
        asyncio.run(catalog.fetch_models(LLMConfig(provider="demo")))


def test_fetch_models_wraps_unexpected_errors(monkeypatch):
    fake = _FakeProvider(error=RuntimeError("boom"))
    monkeypatch.setattr(catalog, "create_llm", lambda config: fake)
    with pytest.raises(ValueError, match="boom"):
        asyncio.run(catalog.fetch_models(LLMConfig(provider="demo")))
