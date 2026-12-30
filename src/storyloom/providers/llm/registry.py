"""Select an LLM implementation from validated configuration."""

from storyloom.config import LLMConfig
from storyloom.providers.base import LLMProvider
from storyloom.providers.llm.demo import DemoLLMProvider


def create_llm(config: LLMConfig) -> LLMProvider:
    if config.provider == "demo":
        return DemoLLMProvider()
    if config.provider == "openai_compatible":
        from storyloom.providers.llm.openai_compat import OpenAICompatibleProvider

        return OpenAICompatibleProvider(config)
    if config.provider == "anthropic":
        from storyloom.providers.llm.anthropic import AnthropicProvider

        return AnthropicProvider(config)
    raise ValueError(f"Unsupported LLM provider: {config.provider}")
