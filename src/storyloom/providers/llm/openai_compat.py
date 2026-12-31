"""OpenAI-compatible HTTP provider with configurable paths and headers."""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator
from typing import Any

import httpx

from storyloom.config import LLMConfig
from storyloom.providers.base import ChatResult, LLMProvider, ToolCall, parse_tool_arguments
from storyloom.providers.errors import ProviderFailure, check_response, map_network_error

_CHAT_SUFFIX = "/chat/completions"


def models_endpoint_path(chat_path: str) -> str:
    """Derive the model-list path from the configured chat completions path."""
    path = "/" + chat_path.strip().strip("/")
    if path.endswith(_CHAT_SUFFIX):
        return path[: -len(_CHAT_SUFFIX)] + "/models"
    return "/v1/models"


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

    def _payload(
        self,
        messages: list[dict[str, str]],
        stream: bool,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        return {
            "model": self.config.model,
            "messages": messages,
            "stream": stream,
            "max_tokens": max_tokens or self.config.max_tokens,
        }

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
    ) -> AsyncIterator[str] | str:
        if not stream:
            try:
                async with self._client() as client:
                    if timeout:
                        client.timeout = httpx.Timeout(timeout)
                    response = await client.post(
                        self.config.resolved_chat_path,
                        json=self._payload(messages, False, max_tokens),
                    )
                    check_response(response)
                    return str(response.json()["choices"][0]["message"]["content"])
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
        text = await self.chat(augmented, stream=False)
        try:
            return json.loads(str(text))
        except json.JSONDecodeError as exc:
            raise ProviderFailure("response") from exc

    async def chat_tools(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ChatResult:
        payload = {
            "model": self.config.model,
            "messages": messages,
            "stream": False,
            "max_tokens": self.config.max_tokens,
        }
        if tools:
            payload["tools"] = tools
        try:
            async with self._client() as client:
                response = await client.post(self.config.resolved_chat_path, json=payload)
                check_response(response)
                data = response.json()
                message = data["choices"][0]["message"]
        except Exception as exc:
            raise exc if isinstance(exc, ProviderFailure) else map_network_error(exc) from exc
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
        return ChatResult(content=str(message.get("content") or ""), tool_calls=calls)
