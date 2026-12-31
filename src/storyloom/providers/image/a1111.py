"""AUTOMATIC1111-compatible txt2img provider (also Forge and SD.Next)."""

from __future__ import annotations

from typing import Any

import httpx

from storyloom.config import ImageConfig
from storyloom.providers.base import ImageProvider
from storyloom.providers.errors import ProviderFailure, check_response, map_network_error


def txt2img_payload(config: ImageConfig, request: dict[str, Any]) -> dict[str, Any]:
    payload = {
        "prompt": request["positive"],
        "negative_prompt": request.get("negative", ""),
        "seed": request.get("seed", -1),
        "width": request.get("width", 1024),
        "height": request.get("height", 1024),
        "steps": request.get("steps", config.steps),
        "cfg_scale": request.get("cfg", config.cfg),
        "sampler_name": request.get("sampler", config.sampler),
        "batch_size": 1,
    }
    checkpoint = str(request.get("model") or config.model or "").strip()
    if checkpoint:
        payload["override_settings"] = {"sd_model_checkpoint": checkpoint}
    return payload


class A1111Provider(ImageProvider):
    def __init__(self, config: ImageConfig):
        self.config = config

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.config.base_url.rstrip("/"),
            timeout=httpx.Timeout(self.config.timeout_seconds),
        )

    async def health(self) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(
                base_url=self.config.base_url.rstrip("/"),
                timeout=httpx.Timeout(min(self.config.timeout_seconds, 15)),
            ) as client:
                response = await client.get("/sdapi/v1/options")
                check_response(response)
                data = response.json()
            model = data.get("sd_model_checkpoint", "") if isinstance(data, dict) else ""
            return {"ok": True, "provider": "a1111", "model": model}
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
                    "/sdapi/v1/txt2img", json=txt2img_payload(self.config, request)
                )
                check_response(response)
                data = response.json()
                images = data.get("images") or []
                if not images:
                    raise ProviderFailure("response")
                info = data.get("info", "{}")
                try:
                    import json

                    parsed_info = json.loads(info) if isinstance(info, str) else info
                except json.JSONDecodeError:
                    parsed_info = {}
                seed = parsed_info.get("seed", request.get("seed", -1))
                model = parsed_info.get("sd_model_name", "")
                return [
                    {
                        "filename": f"a1111-{seed}-{index}.png",
                        "content": encoded,
                        "seed": seed,
                        "model": model,
                    }
                    for index, encoded in enumerate(images, start=1)
                ]
        except Exception as exc:
            raise exc if isinstance(exc, ProviderFailure) else map_network_error(exc) from exc
