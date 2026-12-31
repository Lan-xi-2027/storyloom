"""Provider contracts shared by routes and tests."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

DeltaCallback = Callable[[str], Awaitable[None] | None]


@dataclass(slots=True)
class ToolCall:
    """A provider-requested function call, normalized across APIs."""

    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ChatResult:
    """One non-streaming completion that may contain text and/or tool calls."""

    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


class CompletionText(str):
    """Non-streaming reply text that also records the provider finish reason."""

    finish_reason: str | None

    def __new__(cls, text: str = "", finish_reason: str | None = None) -> CompletionText:
        instance = super().__new__(cls, text)
        instance.finish_reason = finish_reason
        return instance


def parse_tool_arguments(raw: Any) -> dict[str, Any]:
    """Accept dict or JSON-string arguments; never raise on malformed model output."""
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            return {"_raw_arguments": raw[:4000]}
        if isinstance(value, dict):
            return value
        return {"_raw_arguments": raw[:4000]}
    return {}


class LLMProvider(ABC):
    @abstractmethod
    async def health(self) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    async def list_models(self) -> list[str]:
        raise NotImplementedError

    @abstractmethod
    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        stream: bool = True,
        max_tokens: int | None = None,
        timeout: float | None = None,
    ) -> AsyncIterator[str] | Any:
        raise NotImplementedError

    @abstractmethod
    async def chat_json(
        self, messages: list[dict[str, str]], schema: dict[str, Any]
    ) -> dict[str, Any]:
        raise NotImplementedError

    async def chat_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        on_delta: DeltaCallback | None = None,
    ) -> ChatResult:
        """Run one non-streaming completion with tools in OpenAI function-call shape.

        Providers implement native tool calling. A provider without tool support
        should raise ``ProviderFailure("response")``.

        ``on_delta`` is optional: a provider that can stream text while still
        returning tool calls calls it with every text chunk as it arrives (sync or
        async callable). The concatenated chunks must equal ``ChatResult.content``.
        Providers without streaming support may ignore the callback and return the
        full text in ``ChatResult.content``; callers then emit it as one delta.
        """
        raise NotImplementedError


class ImageProvider(ABC):
    @abstractmethod
    async def health(self) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    async def generate(self, request: dict[str, Any]) -> list[dict[str, Any]]:
        raise NotImplementedError
