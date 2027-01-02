"""Rich-text markup, image storage and the native article editor."""

from __future__ import annotations

import gc

import pytest

from storyloom.services.characters import article_text
from storyloom.services.richtext import (
    ImageRun,
    TextRun,
    article_image_path,
    parse_rich,
    plain_text,
    sanitize_alt,
    store_article_image,
    tag_markup,
    text_stats,
)


def test_parse_and_plain_text_round_trip():
    content = (
        '<b>Bold</b> and <span style="color:#D24747">红色</span> '
        '<span style="background-color:#ffe58f">高亮</span>\n'
        "![封面](images/articles/pic.png)"
    )
    runs = parse_rich(content)
    assert TextRun("Bold", ("bold",)) in runs
    assert ImageRun(path="images/articles/pic.png", alt="封面") in runs
    text = plain_text(content)
    assert "<b>" not in text and "span" not in text
    assert "红色" in text and "高亮" in text
    assert "[图片：封面]" in text
    stats = text_stats(content)
    assert stats["images"] == 1
    assert stats["words"] >= 6


def test_unmatched_tags_are_stripped_gracefully():
    assert plain_text("a <b>bold</i> c") == "a bold c"
    assert plain_text("no markup") == "no markup"
    assert plain_text("") == ""
    assert tag_markup("color_ff0000") == (
        '<span style="color:#ff0000">',
        "</span>",
    )
    assert tag_markup("unknown") == ("", "")


def test_store_article_image_is_safe_and_content_addressed(tmp_path):
    source = tmp_path / "photo.png"
    source.write_bytes(b"PNGDATA")
    relative = store_article_image(tmp_path, source)
    assert relative.startswith("images/articles/")
    assert article_image_path(tmp_path, relative) == (tmp_path / relative).resolve()
    assert store_article_image(tmp_path, source) == relative
    assert article_image_path(tmp_path, "../outside.png") is None
    assert article_image_path(tmp_path, "missing.png") is None
    with pytest.raises(ValueError):
        store_article_image(tmp_path, tmp_path / "missing.png")
    note = tmp_path / "note.txt"
    note.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError):
        store_article_image(tmp_path, note)
    assert sanitize_alt("  封面\n(一) [草稿] ") == "封面 一 草稿"


def test_article_text_strips_rich_markup():
    article = {
        "content": '<span style="color:#d24747">雨夜</span>',
        "chapters": [{"content": "<b>第二章</b>"}],
    }
    assert article_text(article) == "雨夜\n\n第二章"


def _native_app(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    from storyloom.desktop.config import desktop_config
    from storyloom.native.app import NativeApplication
    from storyloom.native.runtime import NativeRuntime

    runtime = NativeRuntime(desktop_config(demo=True))
    config = runtime.config
    runtime.close()
    monkeypatch.setattr(
        "storyloom.native.app.messagebox.askyesnocancel", lambda *args, **kwargs: False
    )
    app = NativeApplication(config)
    app.root.withdraw()
    return app


def test_native_editor_round_trip_formatting_and_images(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from PIL import Image

    app = None
    try:
        app = _native_app(tmp_path, monkeypatch)
        app.show_page("articles")
        page = app.pages["articles"]
        article = app.runtime.articles.list()[0]
        page.load_article(article["id"])
        editor = page.editor
        editor.load("第一段文字。\n第二段。")
        assert not editor.dirty

        editor.text.tag_add("sel", "1.0", "1.5")
        editor.apply_color("#d24747")
        assert editor.dirty
        assert '<span style="color:#d24747">第一段文字</span>' in editor.dump_content()
        editor.text.tag_remove("sel", "1.0", "end")
        editor.text.tag_add("sel", "1.0", "1.5")
        editor.toggle_bold()
        dumped = editor.dump_content()
        assert "<b>" in dumped and "color:#d24747" in dumped
        editor.text.tag_remove("sel", "1.0", "end")
        editor.text.tag_add("sel", "1.0", "1.5")
        editor.toggle_highlight()
        assert '<span style="background-color:#ffe58f">' in editor.dump_content()
        editor.clear_format()
        assert editor.dump_content() == "第一段文字。\n第二段。"

        image = tmp_path / "pic.png"
        Image.new("RGB", (160, 90), "#3366aa").save(image)
        editor.text.mark_set("insert", "end-1c")
        assert editor.insert_image_file(image)
        markup = editor.dump_content()
        assert "![pic](images/articles/" in markup
        assert "第一段文字。\n第二段。\n[图片：pic]" in editor.plain_content()
        editor.load(markup)
        assert editor.text.image_names()
        assert editor.dump_content() == markup
        assert page.t("editor.statsImages").format(count=1) in editor.stats_label.cget("text")

        editor.find_var.set("文字")
        editor.show_find()
        editor.find_next(1)
        assert editor.text.get(*editor._selection()) == "文字"
        editor.replace_var.set("文本")
        editor.replace_current()
        assert "第一段文本" in editor.plain_content()
        editor.hide_find()
        assert editor.replace_all() is None
        editor.mark_saved()
        assert not editor.dirty
        # Saving stores the rich markup and reloads cleanly.
        assert page.save()
        stored = app.runtime.articles.get(article["id"])
        assert "![pic](images/articles/" in stored["content"]
        assert not editor.dirty
    finally:
        if app is not None:
            app.close()
        gc.collect()


def test_articles_unsaved_guard_and_chapter_saving(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    app = None
    try:
        app = _native_app(tmp_path, monkeypatch)
        app.show_page("articles")
        page = app.pages["articles"]
        first = app.runtime.articles.get(app.runtime.articles.list()[0]["id"])
        second = app.runtime.articles.create("Second Story", "second body")
        chapter = app.runtime.articles.add_chapter(first["id"], "Chapter One", "chapter body")
        page.refresh_list()
        page.load_article(first["id"], chapter)
        assert page.chapter_id == chapter["id"]
        page.editor.load("章节新内容")
        page.title.delete(0, "end")
        page.title.insert(0, "Chapter One")
        page.editor.text.insert("end-1c", "。")
        app.root.update()
        assert page.editor.dirty

        assert page.save()
        assert page.chapter_id == chapter["id"]
        stored = app.runtime.database.fetch_one(
            "SELECT content FROM chapters WHERE id = ?", (chapter["id"],)
        )
        assert stored["content"] == "章节新内容。"
        assert app.runtime.articles.get(first["id"])["content"] == first["content"]

        page.editor.text.insert("end-1c", "!")
        assert page.save()
        stored = app.runtime.database.fetch_one(
            "SELECT content FROM chapters WHERE id = ?", (chapter["id"],)
        )
        assert stored["content"] == "章节新内容。!"
        assert app.runtime.articles.get(first["id"])["content"] == first["content"]

        # v3.0: selecting another item auto-saves the pending edit silently
        # instead of asking whether to save or discard it.
        prompts: list[str] = []
        monkeypatch.setattr(
            "storyloom.native.articles.messagebox.askyesnocancel",
            lambda *args, **kwargs: prompts.append("prompted") or None,
        )
        page.editor.text.insert("end-1c", "?")
        app.root.update()
        assert page.editor.dirty
        page.tree.selection_set(f"article:{second['id']}")
        page.select_item()
        assert prompts == []
        stored = app.runtime.database.fetch_one(
            "SELECT content FROM chapters WHERE id = ?", (chapter["id"],)
        )
        assert stored["content"] == "章节新内容。!?"
        assert page.current["id"] == second["id"]
        assert page.chapter_id is None
        assert not page.editor.dirty

        # The prompt still guards edits that autosave cannot persist (no title);
        # cancel keeps the editor, discard switches away.
        page.load_article(first["id"], chapter)
        page.title.delete(0, "end")
        page.editor.text.insert("end-1c", "?")
        app.root.update()
        assert page.editor.dirty
        page.tree.selection_set(f"article:{second['id']}")
        page.select_item()
        assert prompts == ["prompted"]
        assert page.current["id"] == first["id"]
        assert page.chapter_id == chapter["id"]
        assert page.editor.dump_content().endswith("?")
        assert page.tree.selection() == (f"chapter:{chapter['id']}",)

        monkeypatch.setattr(
            "storyloom.native.articles.messagebox.askyesnocancel",
            lambda *args, **kwargs: False,
        )
        page.tree.selection_set(f"article:{second['id']}")
        page.select_item()
        assert page.current["id"] == second["id"]
        assert page.chapter_id is None
        assert not page.editor.dirty
        stored = app.runtime.database.fetch_one(
            "SELECT content FROM chapters WHERE id = ?", (chapter["id"],)
        )
        assert stored["content"] == "章节新内容。!?"  # the discarded edit never reached storage
    finally:
        if app is not None:
            app.close()
        gc.collect()


def test_article_rich_content_is_sent_to_ai_pages_as_plain_text(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from storyloom.native.widgets import get_text

    app = None
    try:
        app = _native_app(tmp_path, monkeypatch)
        app.show_page("articles")
        page = app.pages["articles"]
        article = app.runtime.articles.create("Rich", '<span style="color:#d24747">红色</span>正文')
        page.refresh_list(article["id"])
        page.load_article(article["id"])
        assert page.editor.plain_content() == "红色正文"
        page.to_prompts()
        assert app.current_page == "prompts"
        assert get_text(app.pages["prompts"].source) == "红色正文"
        page.to_writing()
        assert app.current_page == "writing"
        assert get_text(app.pages["writing"].source) == "红色正文"
        page.editor.mark_saved()
    finally:
        if app is not None:
            app.close()
        gc.collect()
