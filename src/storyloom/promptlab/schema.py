"""Strict scene schema shared with providers and local validation."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

SCENE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["scenes"],
    "properties": {
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "scene_index",
                    "source_quote",
                    "positive_en",
                    "negative_en",
                    "style_en",
                    "positive_zh",
                    "negative_zh",
                    "style_zh",
                    "notes",
                ],
                "properties": {
                    "scene_index": {"type": "integer"},
                    "source_quote": {"type": "string"},
                    "positive_en": {"type": "string"},
                    "negative_en": {"type": "string"},
                    "style_en": {"type": "string"},
                    "positive_zh": {"type": "string"},
                    "negative_zh": {"type": "string"},
                    "style_zh": {"type": "string"},
                    "notes": {"type": "string"},
                },
            },
        }
    },
}


class Scene(BaseModel):
    model_config = ConfigDict(extra="ignore")

    scene_index: int = Field(ge=1, le=1000)
    source_quote: str = Field(default="", max_length=2000)
    positive_en: str = Field(min_length=1, max_length=10_000)
    negative_en: str = Field(default="", max_length=10_000)
    style_en: str = Field(default="", max_length=10_000)
    positive_zh: str = Field(default="", max_length=10_000)
    negative_zh: str = Field(default="", max_length=10_000)
    style_zh: str = Field(default="", max_length=10_000)
    notes: str = Field(default="", max_length=2000)


class SceneBatch(BaseModel):
    model_config = ConfigDict(extra="ignore")

    scenes: list[Scene] = Field(min_length=1, max_length=50)


def validate_scenes(data: dict[str, Any], expected: int) -> list[Scene]:
    try:
        batch = SceneBatch.model_validate(data)
    except ValidationError as exc:
        raise ValueError(f"Scene schema validation failed: {exc.errors()[0]['msg']}") from exc
    if len(batch.scenes) != expected:
        raise ValueError(f"Expected {expected} scenes, received {len(batch.scenes)}.")
    return batch.scenes
