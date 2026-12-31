"""OpenAI-compatible image generation API provider (local or hosted)."""

from __future__ import annotations

import os
from typing import Any

import httpx

from storyloom.config import ImageConfig
from storyloom.providers.base import ImageProvider
from storyloom.providers.errors import ProviderFailure, check_response, map_network_error

API_KEY_ENV = "STORYLOOM_IMAGE_API_KEY"


def api_url(base_url: str, path: str) -> str:
    base = base_url.rstrip("/")
    if base.endswith("/v1"):
        return base + path
    return base + "/v1" + path


def image_payload(config: ImageConfig, request: dict[str, Any]) -> dict[str, Any]:
    width = int(request.get("width", 1024))
    height = int(request.get("height", 1024))
    payload: dict[str, Any] = {
        "prompt": request["positive"],
        "n": 1,
        "size": f"{width}x{height}",
        "response_format": "b64_json",
    }
    model = str(request.get("model") or config.model or "").strip()
    if model:
        payload["model"] = model
    return payload


class OpenAICompatibleImageProvider(ImageProvider):
    def __init__(self, config: ImageConfig):
        self.config = config

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=httpx.Timeout(self.config.timeout_seconds), headers=self._headers()
        )

    @staticmethod
    def _headers() -> dict[str, str]:
        key = os.environ.get(API_KEY_ENV, "").strip()
        return {"Authorization": f"Bearer {key}"} if key else {}

    async def health(self) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(min(self.config.timeout_seconds, 15)),
                headers=self._headers(),
            ) as client:
                response = await client.get(api_url(self.config.base_url, "/models"))
                check_response(response)
            return {"ok": True, "provider": "openai"}
        except Exception as exc:
            failure = exc if isinstance(exc, ProviderFailure) else map_network_error(exc)
            return {
                "ok": False,
                "kind": failure.kind,
                "status": failure.status,
                "detail": failure.detail,
            }

    async def generate(self, request: dict[str, Any]) -> list[dict[str, Any]]:
        try:
            async with self._client() as client:
                response = await client.post(
                    api_url(self.config.base_url, "/images/generations"),
                    json=image_payload(self.config, request),
                )
                check_response(response)
                data = response.json()
                items = data.get("data") if isinstance(data, dict) else None
                if not isinstance(items, list) or not items:
                    raise ProviderFailure("response")
                seed = request.get("seed", -1)
                model = str(self.config.model or data.get("model") or "openai-image")
                results = []
                for index, item in enumerate(items, start=1):
                    if not isinstance(item, dict):
                        continue
                    encoded = item.get("b64_json")
                    if not encoded and item.get("url"):
                        image_response = await client.get(str(item["url"]))
                        check_response(image_response)
                        import base64

                        encoded = base64.b64encode(image_response.content).decode()
                    if not encoded:
                        continue
                    results.append(
                        {
                            "filename": f"openai-image-{index}.png",
                            "content": encoded,
                            "seed": item.get("seed", seed),
                            "model": model,
                        }
                    )
                if not results:
                    raise ProviderFailure("response")
                return results
        except ProviderFailure:
            raise
        except Exception as exc:
            raise map_network_error(exc) from exc
