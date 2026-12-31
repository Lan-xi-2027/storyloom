"""Anthropic Messages API provider."""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator
from typing import Any

import httpx

from storyloom.config import LLMConfig
from storyloom.providers.base import LLMProvider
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
        messages: list[dict[str, str]],
        stream: bool,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        system = "\n".join(m["content"] for m in messages if m["role"] == "system")
        user_messages = [m for m in messages if m["role"] != "system"]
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
