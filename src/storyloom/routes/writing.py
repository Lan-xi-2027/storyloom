"""Streaming writing assistance over server-sent events."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from storyloom.i18n import negotiate, translate
from storyloom.providers.errors import ProviderFailure
from storyloom.providers.llm.registry import create_llm
from storyloom.services.characters import CharacterService, resolve_mentions
from storyloom.services.writing import writing_messages

router = APIRouter(prefix="/api/writing", tags=["writing"])


class WritingInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["continue", "rewrite"] = "continue"
    text: str = Field(min_length=1, max_length=500_000)
    instruction: str = Field(default="", max_length=10_000)
    article_id: int | None = None
    chapter_id: int | None = None
    character_ids: list[int] = Field(default_factory=list, max_length=50)
    stream: bool = True


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/generate")
async def generate(payload: WritingInput, request: Request) -> StreamingResponse:
    provider = create_llm(request.app.state.config.llm)
    all_characters = CharacterService(request.app.state.database).list()
    selected_ids = set(payload.character_ids)
    chosen = {
        character["id"]: character
        for character in all_characters
        if character["id"] in selected_ids
    }
    for character in resolve_mentions(payload.instruction, all_characters):
        chosen[character["id"]] = character
    messages = writing_messages(
        payload.mode, payload.text, payload.instruction, list(chosen.values())
    )

    async def stream() -> AsyncIterator[str]:
        try:
            result = await provider.chat(messages, stream=payload.stream)
            if isinstance(result, str):
                yield sse("delta", {"text": result})
            else:
                async for token in result:
                    if await request.is_disconnected():
                        yield sse("cancelled", {})
                        return
                    yield sse("delta", {"text": token})
            yield sse("done", {})
        except ProviderFailure as exc:
            language = negotiate(
                request.app.state.config.app.language,
                request.headers.get("accept-language", ""),
            )
            yield sse(
                "error",
                {
                    "kind": exc.kind,
                    "message": translate(f"provider.{exc.kind}", language, status=exc.status),
                },
            )

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
