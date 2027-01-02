# ruff: noqa: RUF001
"""Character "looks" (长相) field: kept separate from clothing and fed to prompts (v3.0)."""

from __future__ import annotations

from storyloom.db import Database
from storyloom.demo import demo_characters
from storyloom.native.i18n import translate
from storyloom.services.characters import (
    CharacterService,
    character_context,
    characters_messages,
)
from storyloom.services.promptlab import build_messages, image_character_context
from storyloom.services.writing import writing_messages


def test_extraction_prompt_separates_looks_from_clothing():
    messages = characters_messages("蓝晞站在雨里，银白长发被风吹起。")
    instruction = messages[-1]["content"]
    assert '"appearance": ONLY what the character physically looks like' in instruction
    assert "face shape and features" in instruction
    assert "Do NOT mention garments, uniforms, accessories" in instruction
    assert '"outfit": ONLY clothing and accessories worn or carried' in instruction
    assert "Do not repeat hair, face or body traits here." in instruction
    # The key itself is unchanged so existing databases and JSON repair keep working.
    assert '"appearance"' in instruction and '"outfit"' in instruction


def test_image_prompt_context_carries_looks_and_outfit_under_clear_labels():
    characters = [
        {
            "name": "蓝晞",
            "age": "22",
            "appearance": "银白偏淡蓝长直发，琥珀金瞳，身材高挑纤细。",
            "outfit": "浅蓝连帽拉链外套，白衬衫，黄色领带。",
        }
    ]
    context = image_character_context(characters)
    assert "Appearance (face, hair, eyes, build — never clothing)" in context
    assert "Outfit (clothing, accessories and props)" in context
    looks_line = next(line for line in context.splitlines() if line.startswith("Appearance"))
    outfit_line = next(line for line in context.splitlines() if line.startswith("Outfit"))
    assert "银白偏淡蓝长直发" in looks_line and "外套" not in looks_line
    assert "浅蓝连帽拉链外套" in outfit_line and "长直发" not in outfit_line
    assert "do not turn clothing into physical traits" in context


def test_prompt_builder_includes_looks_and_keeps_them_consistent():
    from storyloom.promptlab.styles import StyleTemplate

    style = StyleTemplate(
        id="test",
        name_en="Test Style",
        name="测试",
        style="soft anime illustration",
        positive="clean lines",
        negative="blurry",
        notes="",
    )
    characters = [
        {"name": "蓝晞", "appearance": "琥珀金瞳，银白长发。", "outfit": "浅蓝外套。"},
    ]
    messages = build_messages("蓝晞在站台等车。", style, 1, characters=characters)
    combined = "\n".join(message["content"] for message in messages)
    assert "琥珀金瞳，银白长发。" in combined
    assert "浅蓝外套。" in combined
    assert (
        "Keep each character's appearance (face, eyes, hair, build) and outfit (clothing and "
        in combined
    )
    assert "separate and consistent across all scenes" in combined


def test_characters_context_and_writing_use_the_looks_field():
    character = {"name": "蓝晞", "appearance": "琥珀金瞳", "outfit": "浅蓝外套"}
    context = character_context([character])
    assert "Appearance (face, hair, build): 琥珀金瞳" in context
    assert "Outfit: 浅蓝外套" in context

    writing = "\n".join(
        message["content"] for message in writing_messages("continue", "正文", "", [character])
    )
    assert "琥珀金瞳" in writing and "浅蓝外套" in writing


def test_demo_character_looks_do_not_describe_clothing():
    demo = demo_characters()["characters"]
    mara = next(item for item in demo if item["name"] == "Mara")
    porter = next(item for item in demo if item["name"] == "The Porter")
    assert "grey-green eyes" in mara["appearance"] and "hair" in mara["appearance"]
    assert "coat" not in mara["appearance"].lower()
    assert "wool coat" in mara["outfit"]
    assert "uniform" not in porter["appearance"].lower()
    assert "uniform" in porter["outfit"]


def test_chinese_and_english_labels():
    assert translate("characters.appearance", "zh-CN") == "长相（五官 · 发型 · 体型）"
    assert "face" in translate("characters.appearance", "en-US").lower()
    hint_zh = translate("characters.appearanceHint", "zh-CN")
    assert "五官" in hint_zh and "服装" in hint_zh
    hint_en = translate("characters.appearanceHint", "en-US")
    assert "looks like" in hint_en and "outfit" in hint_en


def test_looks_and_outfit_are_stored_independently(tmp_path):
    database = Database(tmp_path / "data")
    database.initialize()
    service = CharacterService(database)
    created = service.create(
        {
            "name": "蓝晞",
            "appearance": "琥珀金瞳，银白长直发，高挑纤细。",
            "outfit": "浅蓝连帽外套。",
        }
    )
    assert created["appearance"].startswith("琥珀金瞳")
    assert created["outfit"] == "浅蓝连帽外套。"
    updated = service.update(created["id"], {"appearance": "眼尾微上挑的琥珀金瞳，身材高挑。"})
    assert updated is not None
    assert "眼尾微上挑" in updated["appearance"]
    assert updated["outfit"] == "浅蓝连帽外套。"  # clothing is untouched by a looks edit
    stored = service.get(created["id"])
    assert stored is not None and stored["appearance"] == "眼尾微上挑的琥珀金瞳，身材高挑。"
