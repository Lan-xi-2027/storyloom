"""Provider preset catalog and model-list helpers for quick API setup."""

from __future__ import annotations

import copy
from typing import Any

from storyloom.config import LLM_PRESETS, LLMConfig
from storyloom.providers.errors import ProviderFailure
from storyloom.providers.llm.registry import create_llm

CATEGORIES = ("commercial", "local", "custom")
_OPENAI_CHAT_PATH = "/v1/chat/completions"


def _entry(
    key: str,
    *,
    en: str,
    zh: str,
    category: str,
    provider: str = "openai_compatible",
    chat_path: str = _OPENAI_CHAT_PATH,
    suggested_models: tuple[str, ...] = (),
    requires_key: bool = True,
) -> dict[str, Any]:
    return {
        "key": key,
        "label": {"en": en, "zh": zh},
        "category": category,
        "provider": provider,
        "base_url": LLM_PRESETS[key],
        "chat_path": chat_path,
        "suggested_models": list(suggested_models),
        "requires_key": requires_key,
    }


CATALOG: tuple[dict[str, Any], ...] = (
    _entry(
        "openai",
        en="OpenAI",
        zh="OpenAI",
        category="commercial",
        suggested_models=("gpt-4o-mini", "gpt-4.1-mini"),
    ),
    _entry(
        "deepseek",
        en="DeepSeek",
        zh="DeepSeek",
        category="commercial",
        suggested_models=("deepseek-chat", "deepseek-reasoner"),
    ),
    _entry(
        "moonshot",
        en="Moonshot Kimi",
        zh="月之暗面 Kimi",
        category="commercial",
        suggested_models=("moonshot-v1-8k",),
    ),
    _entry("openrouter", en="OpenRouter", zh="OpenRouter", category="commercial"),
    _entry(
        "siliconflow",
        en="SiliconFlow",
        zh="硅基流动",
        category="commercial",
        suggested_models=("deepseek-ai/DeepSeek-V3",),
    ),
    _entry(
        "dashscope",
        en="Alibaba DashScope",
        zh="阿里百炼",
        category="commercial",
        suggested_models=("qwen-plus", "qwen-max"),
    ),
    _entry(
        "zhipu",
        en="Zhipu GLM",
        zh="智谱 GLM",
        category="commercial",
        chat_path="/chat/completions",
        suggested_models=("glm-4-plus", "glm-4-flash"),
    ),
    _entry(
        "anthropic",
        en="Anthropic Claude",
        zh="Anthropic Claude",
        category="commercial",
        provider="anthropic",
        chat_path="",
    ),
    _entry(
        "ollama",
        en="Ollama (local)",
        zh="Ollama (本地)",
        category="local",
        requires_key=False,
    ),
    _entry(
        "llamacpp",
        en="llama.cpp (local)",
        zh="llama.cpp (本地)",
        category="local",
        requires_key=False,
    ),
    _entry(
        "lmstudio",
        en="LM Studio (local)",
        zh="LM Studio (本地)",
        category="local",
        requires_key=False,
    ),
    _entry(
        "custom",
        en="Custom endpoint",
        zh="自定义接口",
        category="custom",
        requires_key=False,
    ),
)

_FAILURE_TEXT = {
    "auth": "authentication failed (check the API key)",
    "timeout": "the provider timed out",
    "connection": "could not connect to the provider",
    "not_found": "the provider does not expose a model list endpoint",
    "rate_limit": "the provider rate-limited the request",
    "response": "the provider returned an unreadable response",
}


def preset_entries(category: str | None = None) -> list[dict[str, Any]]:
    """Return copies of the catalog entries, optionally filtered by category."""
    entries = [copy.deepcopy(entry) for entry in CATALOG]
    if category is not None:
        entries = [entry for entry in entries if entry["category"] == category]
    return entries


def preset_for(key: str) -> dict[str, Any]:
    """Return a copy of one catalog entry, or raise for an unknown preset key."""
    for entry in CATALOG:
        if entry["key"] == key:
            return copy.deepcopy(entry)
    raise ValueError(f"Unknown provider preset: {key}")


def apply_preset(base: dict[str, Any] | LLMConfig | None, key: str) -> dict[str, Any]:
    """Return an LLM configuration dict switched to the chosen preset key."""
    entry = preset_for(key)
    if isinstance(base, LLMConfig):
        merged = base.model_dump()
    elif base is None:
        merged = {}
    else:
        merged = dict(base)
    merged.update(
        {
            "provider": entry["provider"],
            "preset": entry["key"],
            "base_url": entry["base_url"],
            "chat_path": entry["chat_path"],
        }
    )
    return merged


def _failure_text(failure: ProviderFailure) -> str:
    if failure.kind == "http":
        return f"the provider returned HTTP {failure.status or 'error'}"
    if failure.kind == "auth" and failure.status:
        return f"{_FAILURE_TEXT['auth']} (HTTP {failure.status})"
    return _FAILURE_TEXT.get(failure.kind, failure.kind)


async def fetch_models(config: LLMConfig) -> list[str]:
    """Return the provider's model ids as a sorted, de-duplicated list."""
    try:
        models = await create_llm(config).list_models()
    except ProviderFailure as exc:
        raise ValueError(f"Could not fetch models: {_failure_text(exc)}.") from exc
    except Exception as exc:
        raise ValueError(f"Could not fetch models: {exc}") from exc
    cleaned = {str(model).strip() for model in models if str(model).strip()}
    return sorted(cleaned)
