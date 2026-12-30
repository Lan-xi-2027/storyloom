from typing import Any

from storyloom.providers.base import ImageProvider


class NoneImageProvider(ImageProvider):
    async def health(self) -> dict[str, Any]:
        return {"ok": True, "provider": "none", "detail": "Prompt-only mode"}

    async def generate(self, request: dict[str, Any]) -> list[dict[str, Any]]:
        return []
