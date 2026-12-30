"""Prompt-run generation, repair, persistence, and history."""

from __future__ import annotations

from typing import Any

from storyloom.config import StoryConfig
from storyloom.db import Database, utcnow
from storyloom.promptlab.assemble import assemble_positive, token_warning
from storyloom.promptlab.json_repair import repair_json
from storyloom.promptlab.schema import SCENE_SCHEMA, Scene, validate_scenes
from storyloom.promptlab.styles import StyleTemplate, get_style
from storyloom.providers.base import LLMProvider


def build_messages(source: str, style: StyleTemplate, count: int) -> list[dict[str, str]]:
    system = (
        "You convert prose into visual-generation prompts. Return strict JSON only. "
        "Each scene must include every field in the supplied schema. Use English for all "
        "_en fields and Simplified Chinese for all _zh fields. Do not send Chinese text "
        "into English generation fields. Preserve meaning rather than inventing named characters."
    )
    user = (
        f"Generate {count} distinct scenes from the source.\n"
        f"Style metadata:\nname: {style.name_en}\nstyle: {style.style}\n"
        f"positive: {style.positive}\nnegative: {style.negative}\nnotes: {style.notes}\n\n"
        f"Source:\n{source}\n\nJSON Schema: {SCENE_SCHEMA}"
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


async def generate_scenes(
    provider: LLMProvider, source: str, style: StyleTemplate, count: int
) -> list[Scene]:
    messages = build_messages(source, style, count)
    first = await provider.chat(messages, stream=False)
    try:
        data = repair_json(str(first))
        return validate_scenes(data, count)
    except ValueError as first_error:
        repair_messages = [
            *messages,
            {"role": "assistant", "content": str(first)[:30_000]},
            {
                "role": "user",
                "content": (
                    "Your response was invalid. Return one corrected strict JSON object only, "
                    f"with exactly {count} scenes and all required fields. Error: {first_error}"
                ),
            },
        ]
        second = await provider.chat(repair_messages, stream=False)
        try:
            return validate_scenes(repair_json(str(second)), count)
        except ValueError as second_error:
            raise ValueError(
                f"Prompt generation failed after one automatic repair attempt: {second_error}"
            ) from second_error


class PromptService:
    def __init__(self, database: Database, config: StoryConfig):
        self.db = database
        self.config = config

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
                final = assemble_positive(scene.style_en, scene.positive_en)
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
        current["final_positive"] = assemble_positive(current["style_en"], current["positive_en"])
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
