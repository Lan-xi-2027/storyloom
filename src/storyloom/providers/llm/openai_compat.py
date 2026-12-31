"""OpenAI-compatible HTTP provider with configurable paths and headers."""

from __future__ import annotations

import inspect
import json
import os
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlparse

import httpx

from storyloom.config import LLMConfig
from storyloom.providers.base import (
    ChatResult,
    CompletionText,
    DeltaCallback,
    LLMProvider,
    ToolCall,
    parse_tool_arguments,
)
from storyloom.providers.errors import ProviderFailure, check_response, map_network_error

_CHAT_SUFFIX = "/chat/completions"


def models_endpoint_path(chat_path: str) -> str:
    """Derive the model-list path from the configured chat completions path."""
    path = "/" + chat_path.strip().strip("/")
    if path.endswith(_CHAT_SUFFIX):
        return path[: -len(_CHAT_SUFFIX)] + "/models"
    return "/v1/models"


def _completion_message(data: Any) -> tuple[dict[str, Any], str | None]:
    choices = data.get("choices") if isinstance(data, dict) else None
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ProviderFailure("response")
    message = choices[0].get("message")
    if not isinstance(message, dict):
        raise ProviderFailure("response")
    finish_reason = choices[0].get("finish_reason")
    return message, str(finish_reason) if finish_reason is not None else None


def _tool_calls_from_message(message: dict[str, Any]) -> list[ToolCall]:
    calls: list[ToolCall] = []
    for index, item in enumerate(message.get("tool_calls") or []):
        if not isinstance(item, dict):
            continue
        function = item.get("function") or {}
        name = str(function.get("name") or "").strip()
        if not name:
            continue
        calls.append(
            ToolCall(
                id=str(item.get("id") or f"call_{index}"),
                name=name,
                arguments=parse_tool_arguments(function.get("arguments")),
            )
        )
    return calls


async def _emit_delta(callback: DeltaCallback | None, text: str) -> None:
    if not text or callback is None:
        return
    result = callback(text)
    if inspect.isawaitable(result):
        await result


class OpenAICompatibleProvider(LLMProvider):
    def __init__(self, config: LLMConfig):
        self.config = config
        self.base_url = config.resolved_base_url

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", **self.config.extra_headers}
        key = os.environ.get(self.config.api_key_env, "")
        if key:
            value = key if self.config.auth_header.lower() != "authorization" else f"Bearer {key}"
            headers[self.config.auth_header] = value
        return headers

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.base_url,
            headers=self._headers(),
            timeout=httpx.Timeout(self.config.timeout_seconds),
        )

    def _models_path(self) -> str:
        return models_endpoint_path(self.config.resolved_chat_path)

    def _deepseek_family(self) -> bool:
        """Detect DeepSeek endpoints/models, which accept the ``thinking`` switch."""
        if str(self.config.preset or "").strip().lower() == "deepseek":
            return True
        host = (urlparse(self.base_url).hostname or "").lower()
        if "api.deepseek.com" in host:
            return True
        return self.config.model.strip().lower().startswith("deepseek")

    def _payload(
        self,
        messages: list[dict[str, str]],
        stream: bool,
        max_tokens: int | None = None,
        *,
        json_mode: bool = False,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": messages,
            "stream": stream,
            "max_tokens": max_tokens or self.config.max_tokens,
        }
        if json_mode and self._deepseek_family():
            # Reasoning models spend the whole output budget on hidden thinking unless
            # it is disabled; without text there is no JSON to parse at all.
            payload["thinking"] = {"type": "disabled"}
            payload["response_format"] = {"type": "json_object"}
        return payload

    async def health(self) -> dict[str, Any]:
        try:
            async with self._client() as client:
                response = await client.get(self._models_path())
                if response.status_code == 404:
                    # Some minimal compatible servers only implement chat completions.
                    return {"ok": True, "provider": self.config.provider, "models_endpoint": False}
                check_response(response)
            return {"ok": True, "provider": self.config.provider}
        except Exception as exc:
            failure = exc if isinstance(exc, ProviderFailure) else map_network_error(exc)
            return {"ok": False, "kind": failure.kind, "status": failure.status}

    async def list_models(self) -> list[str]:
        try:
            async with self._client() as client:
                response = await client.get(self._models_path())
                check_response(response)
                data = response.json().get("data", [])
                return [
                    str(item["id"]) for item in data if isinstance(item, dict) and item.get("id")
                ]
        except Exception as exc:
            raise exc if isinstance(exc, ProviderFailure) else map_network_error(exc) from exc

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        stream: bool = True,
        max_tokens: int | None = None,
        timeout: float | None = None,
        json_mode: bool = False,
    ) -> AsyncIterator[str] | str:
        if not stream:
            try:
                async with self._client() as client:
                    if timeout:
                        client.timeout = httpx.Timeout(timeout)
                    response = await client.post(
                        self.config.resolved_chat_path,
                        json=self._payload(messages, False, max_tokens, json_mode=json_mode),
                    )
                    check_response(response)
                    message, finish_reason = _completion_message(response.json())
                    content = message.get("content")
                    text = "" if content is None else str(content)
                    return CompletionText(text, finish_reason)
            except Exception as exc:
                raise exc if isinstance(exc, ProviderFailure) else map_network_error(exc) from exc

        async def generate() -> AsyncIterator[str]:
            try:
                async with self._client() as client:
                    if timeout:
                        client.timeout = httpx.Timeout(timeout)
                    async with client.stream(
                        "POST",
                        self.config.resolved_chat_path,
                        json=self._payload(messages, True, max_tokens),
                    ) as response:
                        check_response(response)
                        async for line in response.aiter_lines():
                            if not line.startswith("data:"):
                                continue
                            payload = line[5:].strip()
                            if payload == "[DONE]":
                                break
                            if not payload:
                                continue
                            event = json.loads(payload)
                            if event.get("error"):
                                raise ProviderFailure("response")
                            choices = event.get("choices") or []
                            if choices:
                                delta = choices[0].get("delta") or {}
                                content = delta.get("content") or ""
                                if content:
                                    yield str(content)
            except Exception as exc:
                raise exc if isinstance(exc, ProviderFailure) else map_network_error(exc) from exc

        return generate()

    async def chat_json(
        self, messages: list[dict[str, str]], schema: dict[str, Any]
    ) -> dict[str, Any]:
        augmented = list(messages)
        augmented.append(
            {
                "role": "system",
                "content": "Return only a JSON object conforming to this JSON Schema: "
                + json.dumps(schema, ensure_ascii=False),
            }
        )
        text = await self.chat(augmented, stream=False, json_mode=True)
        try:
            return json.loads(str(text))
        except json.JSONDecodeError as exc:
            raise ProviderFailure("response") from exc

    def _tools_payload(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        stream: bool,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": messages,
            "stream": stream,
            "max_tokens": self.config.max_tokens,
        }
        if tools:
            payload["tools"] = tools
        return payload

    @staticmethod
    def _text_from_content(content: Any) -> str:
        if content is None:
            return ""
        if isinstance(content, list):
            parts: list[str] = []
            for part in content:
                if isinstance(part, dict):
                    text = part.get("text")
                    if isinstance(text, str):
                        parts.append(text)
                elif isinstance(part, str):
                    parts.append(part)
            return "".join(parts)
        return str(content)

    async def chat_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        on_delta: DeltaCallback | None = None,
    ) -> ChatResult:
        if on_delta is None:
            return await self._chat_tools_once(messages, tools)
        return await self._chat_tools_streaming(messages, tools, on_delta)

    async def _chat_tools_once(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ChatResult:
        try:
            async with self._client() as client:
                response = await client.post(
                    self.config.resolved_chat_path,
                    json=self._tools_payload(messages, tools, stream=False),
                )
                check_response(response)
                message, _finish_reason = _completion_message(response.json())
        except Exception as exc:
            raise exc if isinstance(exc, ProviderFailure) else map_network_error(exc) from exc
        return ChatResult(
            content=self._text_from_content(message.get("content")),
            tool_calls=_tool_calls_from_message(message),
        )

    async def _chat_tools_streaming(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        on_delta: DeltaCallback,
    ) -> ChatResult:
        parts: list[str] = []
        pending: dict[int, dict[str, str]] = {}

        async def emit(text: str) -> None:
            if text:
                parts.append(text)
                await _emit_delta(on_delta, text)

        try:
            async with self._client() as client:
                stream = client.stream(
                    "POST",
                    self.config.resolved_chat_path,
                    json=self._tools_payload(messages, tools, stream=True),
                )
                async with stream as response:
                    check_response(response)
                    content_type = response.headers.get("content-type", "").lower()
                    if "application/json" in content_type:
                        # Some servers ignore stream=True and return one JSON completion.
                        data = json.loads((await response.aread()).decode("utf-8", "replace"))
                        message, _finish_reason = _completion_message(data)
                        text = self._text_from_content(message.get("content"))
                        await emit(text)
                        return ChatResult(
                            content=text, tool_calls=_tool_calls_from_message(message)
                        )
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        payload = line[5:].strip()
                        if not payload:
                            continue
                        if payload == "[DONE]":
                            break
                        try:
                            event = json.loads(payload)
                        except json.JSONDecodeError:
                            # Ignore keepalive or otherwise non-JSON data lines.
                            continue
                        if not isinstance(event, dict):
                            continue
                        if event.get("error"):
                            raise ProviderFailure("response")
                        choices = event.get("choices") or []
                        if not choices or not isinstance(choices[0], dict):
                            continue
                        delta = choices[0].get("delta") or {}
                        if not isinstance(delta, dict):
                            continue
                        await emit(self._text_from_content(delta.get("content")))
                        for position, item in enumerate(delta.get("tool_calls") or []):
                            if not isinstance(item, dict):
                                continue
                            raw_index = item.get("index")
                            index = raw_index if isinstance(raw_index, int) else position
                            entry = pending.setdefault(index, {"id": "", "name": "", "args": ""})
                            call_id = item.get("id")
                            if call_id:
                                entry["id"] = str(call_id)
                            function = item.get("function") or {}
                            if not isinstance(function, dict):
                                continue
                            name = function.get("name")
                            if name:
                                entry["name"] += str(name)
                            arguments = function.get("arguments")
                            if isinstance(arguments, str):
                                entry["args"] += arguments
                            elif isinstance(arguments, dict):
                                entry["args"] += json.dumps(arguments, ensure_ascii=False)
        except Exception as exc:
            raise exc if isinstance(exc, ProviderFailure) else map_network_error(exc) from exc
        calls: list[ToolCall] = []
        for index in sorted(pending):
            entry = pending[index]
            name = entry["name"].strip()
            if not name:
                continue
            calls.append(
                ToolCall(
                    id=entry["id"] or f"call_{index}",
                    name=name,
                    arguments=parse_tool_arguments(entry["args"]),
                )
            )
        return ChatResult(content="".join(parts), tool_calls=calls)
