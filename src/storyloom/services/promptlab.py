"""Prompt-run generation, repair, persistence, and history."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from storyloom.config import StoryConfig
from storyloom.db import Database, utcnow
from storyloom.promptlab.assemble import assemble_positive, token_warning
from storyloom.promptlab.json_repair import repair_json
from storyloom.promptlab.schema import (
    MIN_DETAIL_LENGTHS,
    SCENE_SCHEMA,
    Scene,
    validate_scenes,
)
from storyloom.promptlab.structured import chat_json_object
from storyloom.promptlab.styles import StyleTemplate, get_style
from storyloom.providers.base import LLMProvider
from storyloom.services.characters import CharacterService

# Professional prompt bundles are much larger than the old tag lists. Three scenes
# fit comfortably inside an 8k output budget, so larger requests are batched.
PROMPT_GENERATION_MAX_TOKENS = 8192
PROMPT_SCENES_PER_CALL = 3
MAX_INJECTED_CHARACTERS = 8
MAX_CHARACTER_FIELD_CHARS = 1800
MAX_CHARACTER_CONTEXT_CHARS = 9000

_ALIAS_SPLIT = re.compile("[,;\uff0c\u3001\uff1b]+")

PROMPT_SYSTEM = (
    "You are a senior concept artist and prompt engineer who writes production-grade "
    "image-generation briefs for professional illustration and cinematic stills. You turn "
    "prose scenes into long, richly detailed visual prompts.\n\n"
    "Return ONE strict JSON object only, matching the supplied JSON Schema exactly. No "
    "markdown, no commentary, no code fences.\n\n"
    "For every scene:\n"
    "- positive_en: a long professional English prompt of about 180-320 words (never below "
    "the schema minLength), written as one flowing, comma-separated description. Put the "
    "medium, shot type, main subject and action in the first sentence, because some image "
    "backends weight the opening tokens most, then expand the supporting detail. Cover, "
    "wherever the scene calls for it:\n"
    "  * composition and camera: shot type (wide, medium, close-up), camera angle, lens or "
    "focal length, framing, focal point, foreground/midground/background layers, depth of "
    "field, rule of thirds or leading lines;\n"
    "  * characters: how many, apparent age, build and height, hair colour, length and "
    "style, eye colour, facial features, expression and gaze, pose and gesture, exact "
    "clothing with colours, materials, patterns and accessories, plus the props they hold;\n"
    "  * setting: location, architecture, furniture, weather, time of day, surface "
    "textures, background props and small storytelling details;\n"
    "  * lighting and colour: key, fill and rim light, practical light sources, shadows, "
    "colour temperature, palette, contrast and reflections;\n"
    "  * mood and motion: atmosphere, emotion, dynamic cues such as rain, sparks, smoke, "
    "fabric motion or motion blur;\n"
    "  * style and finish: rendering medium, linework, shading, texture, colour grading "
    "and quality anchors.\n"
    "- Ground the prompt in the source. Keep every character name, outfit, prop, location, "
    "time, weather and action the prose gives, and never contradict it. Write CJK character "
    "names in Latin transliteration inside English fields (for example 蓝晞 -> Lan Xi), and "
    "keep the original script in the Chinese fields, source_quote and notes. If two "
    "different names would romanize identically, add a short distinguishing label (for "
    "example 'Lan Xi, the crouching girl') so every scene stays unambiguous. You may add "
    "plausible, consistent visual details (camera choice, lighting, textures, background "
    "elements) that make the image richer; mention the main additions in notes.\n"
    "- Keep each character's appearance (face, eyes, hair, build) and outfit (clothing and "
    "accessories) separate and consistent across all scenes: the appearance block describes "
    "what the person looks like, the outfit block describes what they wear. Never describe "
    "clothing as body features or drop the appearance details when a profile provides them.\n"
    "- negative_en: a thorough English negative prompt with at least 20 comma-separated "
    "items: anatomy errors (extra fingers, fused fingers, deformed hands, extra limbs, "
    "missing limbs), artifacts (blurry, lowres, jpeg artifacts, watermark, signature, logo, "
    "text, caption, cropped, out of frame), unwanted style contamination for this style, "
    "duplicate characters, bad proportions, distorted props, broken perspective, cluttered "
    "composition and flat or harsh lighting.\n"
    "- style_en: a professional English style descriptor of about 70-120 words (never below "
    "the schema minLength): medium, linework, rendering, shading, lighting treatment, "
    "texture, colour grading, finish and quality anchors. Derive it from the supplied "
    "style template, ground it in this scene, and repeat the same descriptor in every "
    "scene.\n"
    "- positive_zh, negative_zh, style_zh: complete, faithful Simplified Chinese "
    "translations of the three English fields, with the same level of detail. Never leave "
    "them empty or abbreviated.\n"
    "- source_quote: the exact sentence(s) from the source that the scene depicts.\n"
    "- notes: 1-3 sentences (Simplified Chinese is welcome) explaining which source details "
    "were used and which visual details you added or inferred.\n\n"
    "Rules:\n"
    "- English fields must contain no Chinese, Japanese or full-width characters at all; "
    "romanize CJK names and terms in positive_en, negative_en and style_en.\n"
    "- Do not render dialogue, subtitles, captions, speech bubbles, logos, watermarks or "
    "readable text inside the image. Represent spoken lines through expression, pose and "
    "staging instead.\n"
    "- Each scene is one clear, distinct visual moment. Do not repeat the same shot.\n"
    "- Use the requested scene_index values exactly and return exactly the requested "
    "number of scenes.\n"
    "- Never answer with a short tag list: every positive_en must read like a "
    "professional illustration brief, not a few keywords."
)

_IMAGE_CHARACTER_FIELDS: tuple[tuple[str, str], ...] = (
    ("aliases", "Aliases"),
    ("role", "Role"),
    ("age", "Age"),
    ("gender", "Gender"),
    ("appearance", "Appearance (face, hair, eyes, build — never clothing)"),
    ("outfit", "Outfit (clothing, accessories and props)"),
    ("summary", "Summary"),
)


def _clean_field(value: Any) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:MAX_CHARACTER_FIELD_CHARS]


def image_character_context(characters: list[dict[str, Any]] | None) -> str:
    """Render compact profiles that matter for illustration, or an empty string."""
    blocks: list[str] = []
    used = 0
    for character in characters or []:
        if not isinstance(character, Mapping):
            continue
        name = _clean_field(character.get("name", ""))
        if not name:
            continue
        lines = [f"[Character] {name}"]
        for field, label in _IMAGE_CHARACTER_FIELDS:
            value = _clean_field(character.get(field, ""))
            if value:
                lines.append(f"{label}: {value}")
        block = "\n".join(lines)[:MAX_CHARACTER_CONTEXT_CHARS]
        if blocks and used + len(block) > MAX_CHARACTER_CONTEXT_CHARS:
            break
        blocks.append(block)
        used += len(block)
    if not blocks:
        return ""
    return (
        "Character profiles (match these names, ages and appearances — face, eyes, hair, "
        "skin, build — and outfits exactly in every scene; do not contradict them, do not "
        "turn clothing into physical traits, and do not invent different clothing):\n\n"
        + "\n\n".join(blocks)
    )


def mentioned_characters(
    source: str, characters: list[dict[str, Any]] | None
) -> list[dict[str, Any]]:
    """Return characters whose name or a multi-character alias appears in the text."""
    if not source or not characters:
        return []
    haystack = source.casefold()
    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for character in characters:
        if not isinstance(character, Mapping):
            continue
        name = str(character.get("name") or "").strip()
        if not name:
            continue
        tokens = [name, *_ALIAS_SPLIT.split(str(character.get("aliases") or ""))]
        if not any(
            len(token.strip()) >= 2 and token.strip().casefold() in haystack for token in tokens
        ):
            continue
        key = str(character.get("id") or name).casefold()
        if key in seen:
            continue
        seen.add(key)
        selected.append(dict(character))
        if len(selected) >= MAX_INJECTED_CHARACTERS:
            break
    return selected


def build_messages(
    source: str,
    style: StyleTemplate,
    count: int,
    *,
    characters: list[dict[str, Any]] | None = None,
    start_index: int = 1,
) -> list[dict[str, str]]:
    end_index = start_index + count - 1
    schema = json.dumps(SCENE_SCHEMA, ensure_ascii=False, indent=2)
    if count == 1:
        task = f"Generate 1 distinct scene from the source with scene_index {start_index}."
    else:
        task = (
            f"Generate {count} distinct scenes from the source with scene_index "
            f"{start_index} through {end_index}."
        )
    parts = [
        task,
        (
            "Deliver professional, production-ready prompts, not short tag lists: each "
            f"positive_en about 180-320 words (minLength {MIN_DETAIL_LENGTHS['positive_en']}), "
            "style_en about 70-120 words, negative_en at least 20 items, and full "
            "Simplified Chinese translations. Start each positive_en with the main subject, "
            "action and composition, because some image backends weight the opening tokens "
            "most."
        ),
        (
            "Style template (expand it into the scene-specific style_en):\n"
            f"name: {style.name_en}\n"
            f"style: {style.style}\n"
            f"positive anchors: {style.positive}\n"
            f"negative anchors: {style.negative}\n"
            f"notes: {style.notes}"
        ),
    ]
    profiles = image_character_context(characters)
    if profiles:
        parts.append(profiles)
    parts.append(f"Source:\n{source}")
    parts.append(f"JSON Schema:\n{schema}")
    return [
        {"role": "system", "content": PROMPT_SYSTEM},
        {"role": "user", "content": "\n\n".join(parts)},
    ]


async def _generate_scene_batch(
    provider: LLMProvider,
    source: str,
    style: StyleTemplate,
    count: int,
    start_index: int,
    characters: list[dict[str, Any]] | None,
) -> list[Scene]:
    messages = build_messages(source, style, count, characters=characters, start_index=start_index)
    end_index = start_index + count - 1
    expectation = (
        "Return ONLY one corrected strict JSON object with the key "
        f'"scenes": exactly {count} scene objects numbered {start_index} through '
        f"{end_index} and every required field from the JSON Schema, each field meeting "
        "its minLength and the professional-detail rules, with English-only English fields "
        "(romanize CJK names) and complete Simplified Chinese translations."
    )

    def parse(raw: str) -> list[Scene]:
        return validate_scenes(repair_json(raw), count)

    return await chat_json_object(
        provider,
        messages,
        parse=parse,
        expectation=expectation,
        prefix="Prompt generation failed after one automatic repair attempt",
        max_tokens=PROMPT_GENERATION_MAX_TOKENS,
    )


async def generate_scenes(
    provider: LLMProvider,
    source: str,
    style: StyleTemplate,
    count: int,
    *,
    characters: list[dict[str, Any]] | None = None,
) -> list[Scene]:
    scenes: list[Scene] = []
    start_index = 1
    remaining = count
    while remaining > 0:
        size = min(PROMPT_SCENES_PER_CALL, remaining)
        batch = await _generate_scene_batch(provider, source, style, size, start_index, characters)
        for offset, scene in enumerate(batch):
            scenes.append(scene.model_copy(update={"scene_index": start_index + offset}))
        start_index += size
        remaining -= size
    return scenes


class PromptService:
    def __init__(self, database: Database, config: StoryConfig):
        self.db = database
        self.config = config

    def reference_characters(self, source: str) -> list[dict[str, Any]]:
        """Profiles for characters named in the source, used to keep art consistent."""
        return mentioned_characters(source, CharacterService(self.db).list())

    def persist(
        self,
        source: str,
        style: StyleTemplate,
        scenes: list[Scene],
        article_id: int | None,
        chapter_id: int | None,
        width: int,
        height: int,
        create_image: bool,
    ) -> dict[str, Any]:
        now = utcnow()
        with self.db.transaction() as connection:
            cursor = connection.execute(
                "INSERT INTO prompt_runs(article_id, chapter_id, style_id, style_name, "
                "source_text, "
                "scene_count, width, height, create_image, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'completed', ?)",
                (
                    article_id,
                    chapter_id,
                    style.id,
                    style.name_en,
                    source,
                    len(scenes),
                    width,
                    height,
                    int(create_image),
                    now,
                ),
            )
            run_id = int(cursor.lastrowid)
            for scene in scenes:
                final = assemble_positive(scene.positive_en, scene.style_en)
                connection.execute(
                    "INSERT INTO prompt_items(run_id, scene_index, source_quote, positive_en, "
                    "negative_en, style_en, positive_zh, negative_zh, style_zh, notes, "
                    "final_positive, token_warning) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        run_id,
                        scene.scene_index,
                        scene.source_quote,
                        scene.positive_en,
                        scene.negative_en,
                        scene.style_en,
                        scene.positive_zh,
                        scene.negative_zh,
                        scene.style_zh,
                        scene.notes,
                        final,
                        int(token_warning(final, self.config.promptlab.max_tokens_warn)),
                    ),
                )
        return self.get_run(run_id)

    def get_run(self, run_id: int) -> dict[str, Any] | None:
        run = self.db.fetch_one("SELECT * FROM prompt_runs WHERE id = ?", (run_id,))
        if run:
            run["items"] = self.db.fetch_all(
                "SELECT * FROM prompt_items WHERE run_id = ? ORDER BY scene_index", (run_id,)
            )
        return run

    def history(self) -> list[dict[str, Any]]:
        return self.db.fetch_all("SELECT * FROM prompt_runs ORDER BY created_at DESC LIMIT 200")

    def update_item(self, item_id: int, values: dict[str, Any]) -> dict[str, Any] | None:
        current = self.db.fetch_one("SELECT * FROM prompt_items WHERE id = ?", (item_id,))
        if not current:
            return None
        allowed = {
            "source_quote",
            "positive_en",
            "negative_en",
            "style_en",
            "positive_zh",
            "negative_zh",
            "style_zh",
            "notes",
        }
        fields = {key: value for key, value in values.items() if key in allowed}
        for key, value in fields.items():
            current[key] = str(value)
        current["final_positive"] = assemble_positive(current["positive_en"], current["style_en"])
        current["token_warning"] = int(
            token_warning(current["final_positive"], self.config.promptlab.max_tokens_warn)
        )
        assignments = ", ".join(
            f"{key} = ?" for key in (*fields, "final_positive", "token_warning")
        )
        parameters = [fields[key] for key in fields]
        parameters.extend([current["final_positive"], current["token_warning"], item_id])
        self.db.execute(f"UPDATE prompt_items SET {assignments} WHERE id = ?", tuple(parameters))
        return self.db.fetch_one("SELECT * FROM prompt_items WHERE id = ?", (item_id,))


def style_for_request(config: StoryConfig, style_id: str) -> StyleTemplate | None:
    return get_style(config.data_dir, style_id)
