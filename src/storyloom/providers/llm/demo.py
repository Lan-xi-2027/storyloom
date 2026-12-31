"""Offline deterministic provider used only in explicit demo mode."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from storyloom.providers.base import LLMProvider


class DemoLLMProvider(LLMProvider):
    async def health(self) -> dict[str, Any]:
        return {"ok": True, "provider": "demo", "detail": "Offline demo provider"}

    async def list_models(self) -> list[str]:
        return ["local-demo"]

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        stream: bool = True,
        max_tokens: int | None = None,
        timeout: float | None = None,
    ) -> AsyncIterator[str] | str:
        prompt = messages[-1]["content"] if messages else ""
        if '"merges"' in prompt or '"queries"' in prompt:
            text = __import__("json").dumps({"queries": [], "merges": []}, ensure_ascii=False)
        elif '"relations"' in prompt and '"source_id"' in prompt:
            from storyloom.demo import demo_relations

            text = __import__("json").dumps(demo_relations(prompt), ensure_ascii=False)
        elif '"characters"' in prompt and '"aliases"' in prompt:
            from storyloom.demo import demo_characters

            text = __import__("json").dumps(demo_characters(), ensure_ascii=False)
        elif '"scenes"' in prompt or "strict JSON" in prompt:
            from storyloom.demo import demo_scenes

            scene_prompt = "\n".join(message["content"] for message in messages)
            text = __import__("json").dumps(demo_scenes(scene_prompt), ensure_ascii=False)
        else:
            text = (
                "\n\nThe station lights came on one by one as the evening train approached. "
                "Mara folded the unfinished letter and listened to the rails hum. For the first "
                "time that day, leaving felt less like an escape and more like a choice."
            )
        if not stream:
            return text

        async def generate() -> AsyncIterator[str]:
            for token in text.split(" "):
                await asyncio.sleep(0.015)
                yield token + " "

        return generate()

    async def chat_json(
        self, messages: list[dict[str, str]], schema: dict[str, Any]
    ) -> dict[str, Any]:
        import json

        result = await self.chat(messages, stream=False)
        return json.loads(result)
