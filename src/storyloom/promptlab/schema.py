"""Strict scene schema shared with providers and local validation."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

# A professional, production-grade prompt bundle is much longer than a tag list.
# These floors are deliberately much lower than the generated targets so the
# model has room to phrase things naturally, while short "few keywords" replies
# are rejected and retried with an explicit explanation.
MIN_DETAIL_LENGTHS: dict[str, int] = {
    "positive_en": 800,
    "negative_en": 180,
    "style_en": 300,
    "positive_zh": 350,
    "negative_zh": 100,
    "style_zh": 150,
}

ENGLISH_FIELDS: tuple[str, ...] = ("positive_en", "negative_en", "style_en")
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")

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
                    "scene_index": {
                        "type": "integer",
                        "minimum": 1,
                        "description": "Sequential scene number exactly as requested in the task.",
                    },
                    "source_quote": {
                        "type": "string",
                        "description": (
                            "Verbatim sentence(s) from the source that this scene depicts."
                        ),
                    },
                    "positive_en": {
                        "type": "string",
                        "minLength": MIN_DETAIL_LENGTHS["positive_en"],
                        "description": (
                            "Long professional English image prompt, about 180-320 words: "
                            "composition and camera, every visible character (age, build, hair, "
                            "eyes, face, expression, pose, exact outfit and props), setting and "
                            "background, lighting, colour palette, mood and motion, style and "
                            "render finish. Subject and action first, then supporting detail."
                        ),
                    },
                    "negative_en": {
                        "type": "string",
                        "minLength": MIN_DETAIL_LENGTHS["negative_en"],
                        "description": (
                            "Thorough English negative prompt, at least 20 comma-separated "
                            "items: anatomy errors, artifacts, text/watermarks, style "
                            "contamination, bad composition and distorted props."
                        ),
                    },
                    "style_en": {
                        "type": "string",
                        "minLength": MIN_DETAIL_LENGTHS["style_en"],
                        "description": (
                            "Professional English style descriptor, about 70-120 words: medium, "
                            "linework, rendering, shading, lighting, texture, colour grading and "
                            "finish. Derived from the supplied style template and consistent "
                            "across every scene."
                        ),
                    },
                    "positive_zh": {
                        "type": "string",
                        "minLength": MIN_DETAIL_LENGTHS["positive_zh"],
                        "description": (
                            "Complete, faithful Simplified Chinese translation of positive_en "
                            "with the same level of detail, not a summary."
                        ),
                    },
                    "negative_zh": {
                        "type": "string",
                        "minLength": MIN_DETAIL_LENGTHS["negative_zh"],
                        "description": "Complete Simplified Chinese translation of negative_en.",
                    },
                    "style_zh": {
                        "type": "string",
                        "minLength": MIN_DETAIL_LENGTHS["style_zh"],
                        "description": "Complete Simplified Chinese translation of style_en.",
                    },
                    "notes": {
                        "type": "string",
                        "description": (
                            "1-3 sentences: which source details were used and which visual "
                            "details were added or inferred."
                        ),
                    },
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
    shortfalls: list[str] = []
    language_issues: list[str] = []
    for scene in batch.scenes:
        for field, minimum in MIN_DETAIL_LENGTHS.items():
            length = len(str(getattr(scene, field)).strip())
            if length < minimum:
                shortfalls.append(
                    f"scene {scene.scene_index} {field} is {length} characters "
                    f"(needs at least {minimum})"
                )
        for field in ENGLISH_FIELDS:
            match = _CJK.search(str(getattr(scene, field)))
            if match:
                language_issues.append(
                    f"scene {scene.scene_index} {field} contains CJK text ({match.group(0)!r})"
                )
    problems: list[str] = []
    if shortfalls:
        problems.append(
            "Prompt detail is below the professional minimum: "
            + "; ".join(shortfalls[:8])
            + ". Rewrite every listed field as a rich, professional prompt."
        )
    if language_issues:
        problems.append(
            "English prompts must be English only: "
            + "; ".join(language_issues[:6])
            + ". Romanize CJK names and terms in the English fields; keep the original "
            "names only in the Chinese fields, source_quote and notes."
        )
    if problems:
        raise ValueError(" ".join(problems))
    return batch.scenes
