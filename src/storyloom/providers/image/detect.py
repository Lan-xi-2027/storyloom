"""Detect a local image backend that is already running on a loopback port."""

from __future__ import annotations

import httpx

from storyloom.config import StoryConfig

COMFYUI_DEFAULT_URL = "http://127.0.0.1:8188"
A1111_DEFAULT_URL = "http://127.0.0.1:7860"
PROBES: tuple[tuple[str, str, str], ...] = (
    ("comfyui", COMFYUI_DEFAULT_URL, "/system_stats"),
    ("a1111", A1111_DEFAULT_URL, "/sdapi/v1/sd-models"),
)


def detect_local_image_backend(
    timeout: float = 0.8, *, transport: httpx.BaseTransport | None = None
) -> tuple[str, str] | None:
    """Return ``(provider, base_url)`` for a reachable local backend, else ``None``.

    Only the default loopback addresses are probed: ComfyUI first, then the
    A1111 / Forge / SD.Next web API. A service that answers with an unexpected
    payload is ignored so another application on the same port is never adopted.
    """
    for provider, base_url, path in PROBES:
        try:
            if transport is None:
                client = httpx.Client(base_url=base_url, timeout=timeout)
            else:
                client = httpx.Client(base_url=base_url, timeout=timeout, transport=transport)
            with client:
                response = client.get(path)
            if response.status_code != 200:
                continue
            payload = response.json()
        except (httpx.HTTPError, ValueError):
            continue
        if provider == "comfyui" and isinstance(payload, dict):
            return provider, base_url
        if provider == "a1111" and isinstance(payload, list):
            return provider, base_url
    return None


def adopt_local_image_backend(config: StoryConfig, *, timeout: float = 0.8) -> str | None:
    """Enable a detected local backend on ``config`` when image generation is off."""
    if config.image.provider != "none" or not config.image.auto_detect:
        return None
    detected = detect_local_image_backend(timeout=timeout)
    if detected is None:
        return None
    provider, base_url = detected
    config.image = config.image.model_copy(update={"provider": provider, "base_url": base_url})
    return provider
