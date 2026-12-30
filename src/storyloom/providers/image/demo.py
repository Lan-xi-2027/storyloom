"""Generate small local SVG demo images without external dependencies."""

import base64
from typing import Any

from storyloom.providers.base import ImageProvider


class DemoImageProvider(ImageProvider):
    async def health(self) -> dict[str, Any]:
        return {"ok": True, "provider": "demo", "detail": "Offline SVG demo provider"}

    async def generate(self, request: dict[str, Any]) -> list[dict[str, Any]]:
        width = int(request.get("width", 1024))
        height = int(request.get("height", 1024))
        seed = int(request.get("seed", 42))
        hue = seed % 360
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 800 600"><rect width="800" height="600" fill="hsl({hue},35%,18%)"/>'
            f'<circle cx="590" cy="160" r="90" fill="hsl({(hue + 70) % 360},60%,65%)" opacity=".7"/>'
            '<path d="M0 450 Q200 270 400 450 T800 410 V600 H0Z" fill="hsl(220,25%,10%)"/>'
            '<text x="45" y="75" fill="white" font-family="sans-serif" font-size="28">StoryLoom demo</text>'
            '<text x="45" y="112" fill="white" opacity=".75" font-family="sans-serif" font-size="16">Local placeholder — no model called</text></svg>'
        )
        return [
            {
                "filename": f"demo-{seed}.svg",
                "content": base64.b64encode(svg.encode()).decode(),
                "seed": seed,
                "model": "local-svg-demo",
            }
        ]
