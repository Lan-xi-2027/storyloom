"""Anthropic Messages API provider."""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator
from typing import Any

import httpx

from storyloom.config import LLMConfig
from storyloom.providers.base import (
    ChatResult,
    DeltaCallback,
    LLMProvider,
    ToolCall,
    parse_tool_arguments,
)
from storyloom.providers.errors import ProviderFailure, check_response, map_network_error


class AnthropicProvider(LLMProvider):
    def __init__(self, config: LLMConfig):
        self.config = config
        self.base_url = (config.base_url or "https://api.anthropic.com").rstrip("/")

    def _headers(self) -> dict[str, str]:
        key = os.environ.get(self.config.api_key_env, "")
        headers = {
            "Content-Type": "application/json",
            "anthropic-version": "2023-06-01",
            **self.config.extra_headers,
        }
        if key:
            headers["x-api-key"] = key
        return headers

    def _payload(
        self,
        messages: list[dict[str, Any]],
        stream: bool,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        system, user_messages = self._convert_messages(messages)
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": user_messages,
            "max_tokens": max_tokens or self.config.max_tokens,
            "stream": stream,
        }
        if system:
            payload["system"] = system
        return payload

    async def health(self) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url,
                headers=self._headers(),
                timeout=self.config.timeout_seconds,
            ) as client:
                response = await client.get("/v1/models")
                check_response(response)
            return {"ok": True, "provider": "anthropic"}
        except Exception as exc:
            failure = exc if isinstance(exc, ProviderFailure) else map_network_error(exc)
            return {"ok": False, "kind": failure.kind, "status": failure.status}

    async def list_models(self) -> list[str]:
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url,
                headers=self._headers(),
                timeout=self.config.timeout_seconds,
            ) as client:
                response = await client.get("/v1/models")
                check_response(response)
                return [item["id"] for item in response.json().get("data", [])]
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
                async with httpx.AsyncClient(
                    base_url=self.base_url,
                    headers=self._headers(),
                    timeout=timeout or self.config.timeout_seconds,
                ) as client:
                    response = await client.post(
                        "/v1/messages", json=self._payload(messages, False, max_tokens)
                    )
                    check_response(response)
                    return "".join(
                        block.get("text", "")
                        for block in response.json().get("content", [])
                        if block.get("type") == "text"
                    )
            except Exception as exc:
                raise exc if isinstance(exc, ProviderFailure) else map_network_error(exc) from exc

        async def generate() -> AsyncIterator[str]:
            try:
                async with (
                    httpx.AsyncClient(
                        base_url=self.base_url,
                        headers=self._headers(),
                        timeout=timeout or self.config.timeout_seconds,
                    ) as client,
                    client.stream(
                        "POST", "/v1/messages", json=self._payload(messages, True, max_tokens)
                    ) as response,
                ):
                    check_response(response)
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        event = json.loads(line[5:].strip())
                        if event.get("type") == "content_block_delta":
                            text = event.get("delta", {}).get("text", "")
                            if text:
                                yield text
            except Exception as exc:
                raise exc if isinstance(exc, ProviderFailure) else map_network_error(exc) from exc

        return generate()

    async def chat_json(
        self, messages: list[dict[str, str]], schema: dict[str, Any]
    ) -> dict[str, Any]:
        augmented = list(messages)
        augmented.append(
            {
                "role": "user",
                "content": "Return only JSON conforming to this schema: "
                + json.dumps(schema, ensure_ascii=False),
            }
        )
        text = await self.chat(augmented, stream=False)
        try:
            return json.loads(str(text))
        except json.JSONDecodeError as exc:
            raise ProviderFailure("response") from exc

    @staticmethod
    def _convert_messages(messages: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
        """Translate OpenAI-style history (including tool calls) into Anthropic messages."""
        system_parts: list[str] = []
        converted: list[dict[str, Any]] = []

        def append(role: str, blocks: list[dict[str, Any]]) -> None:
            if not blocks:
                return
            if converted and converted[-1]["role"] == role:
                converted[-1]["content"].extend(blocks)
            else:
                converted.append({"role": role, "content": blocks})

        for message in messages:
            role = message.get("role")
            if role == "system":
                system_parts.append(str(message.get("content") or ""))
                continue
            if role == "assistant":
                blocks: list[dict[str, Any]] = []
                content = message.get("content")
                if content:
                    blocks.append({"type": "text", "text": str(content)})
                for call in message.get("tool_calls") or []:
                    function = call.get("function") or {}
                    blocks.append(
                        {
                            "type": "tool_use",
                            "id": str(call.get("id") or ""),
                            "name": str(function.get("name") or ""),
                            "input": parse_tool_arguments(function.get("arguments")),
                        }
                    )
                append("assistant", blocks)
                continue
            if role == "tool":
                append(
                    "user",
                    [
                        {
                            "type": "tool_result",
                            "tool_use_id": str(message.get("tool_call_id") or ""),
                            "content": str(message.get("content") or ""),
                        }
                    ],
                )
                continue
            content = message.get("content")
            if isinstance(content, list):
                append("user", AnthropicProvider._user_content_blocks(content))
            else:
                text = str(content or "")
                if text:
                    append("user", [{"type": "text", "text": text}])
        return "\n".join(part for part in system_parts if part), converted

    @staticmethod
    def _user_content_blocks(parts: list[Any]) -> list[dict[str, Any]]:
        """Translate OpenAI-style content parts (text + image_url) to Anthropic blocks."""
        blocks: list[dict[str, Any]] = []
        for part in parts:
            if not isinstance(part, dict):
                if str(part).strip():
                    blocks.append({"type": "text", "text": str(part)})
                continue
            if part.get("type") == "text":
                text = str(part.get("text") or "")
                if text:
                    blocks.append({"type": "text", "text": text})
                continue
            if part.get("type") == "image_url":
                image = part.get("image_url")
                url = str(image.get("url") or "") if isinstance(image, dict) else ""
                if url.startswith("data:") and ";base64," in url:
                    header, data = url.split(",", 1)
                    media_type = header[5:].split(";")[0] or "image/jpeg"
                    blocks.append(
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": media_type,
                                "data": data,
                            },
                        }
                    )
                elif url.startswith(("http://", "https://")):
                    blocks.append({"type": "image", "source": {"type": "url", "url": url}})
        return blocks

    @staticmethod
    def _convert_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
        converted: list[dict[str, Any]] = []
        for item in tools:
            function = item.get("function") or {}
            name = str(function.get("name") or "").strip()
            if not name:
                continue
            converted.append(
                {
                    "name": name,
                    "description": str(function.get("description") or ""),
                    "input_schema": function.get("parameters")
                    or {"type": "object", "properties": {}},
                }
            )
        return converted

    async def chat_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        on_delta: DeltaCallback | None = None,
    ) -> ChatResult:
        # Anthropic tool calls stay non-streaming here; the caller emits the final text.
        del on_delta
        system, converted = self._convert_messages(messages)
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": converted,
            "max_tokens": self.config.max_tokens,
            "stream": False,
        }
        if system:
            payload["system"] = system
        converted_tools = self._convert_tools(tools)
        if converted_tools:
            payload["tools"] = converted_tools
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url,
                headers=self._headers(),
                timeout=self.config.timeout_seconds,
            ) as client:
                response = await client.post("/v1/messages", json=payload)
                check_response(response)
                blocks = response.json().get("content", [])
        except Exception as exc:
            raise exc if isinstance(exc, ProviderFailure) else map_network_error(exc) from exc
        texts: list[str] = []
        calls: list[ToolCall] = []
        for block in blocks or []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text":
                texts.append(str(block.get("text") or ""))
            elif block.get("type") == "tool_use":
                name = str(block.get("name") or "").strip()
                if not name:
                    continue
                calls.append(
                    ToolCall(
                        id=str(block.get("id") or f"call_{len(calls)}"),
                        name=name,
                        arguments=parse_tool_arguments(block.get("input")),
                    )
                )
        return ChatResult(content="".join(texts), tool_calls=calls)
