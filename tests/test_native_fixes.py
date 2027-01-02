"""Regression tests for the v1.0 bug-audit fixes."""

from __future__ import annotations

import asyncio
import gc
import sqlite3
import time

import pytest

from storyloom.config import StoryConfig
from storyloom.db import Database, utcnow
from storyloom.services.backup import export_archive, restore_archive


def _demo_runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    from storyloom.desktop.config import desktop_config
    from storyloom.native.runtime import NativeRuntime

    return NativeRuntime(desktop_config(demo=True))


def _native_app(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    from storyloom.desktop.config import desktop_config
    from storyloom.native.app import NativeApplication
    from storyloom.native.runtime import NativeRuntime

    monkeypatch.setattr(
        "storyloom.native.articles.messagebox.askyesnocancel", lambda *args, **kwargs: False
    )
    runtime = NativeRuntime(desktop_config(demo=True))
    config = runtime.config
    runtime.close()
    app = NativeApplication(config)
    app.root.withdraw()
    return app


def test_agent_keeps_rich_article_formatting_on_whole_rewrite(tmp_path, monkeypatch):
    from storyloom.services.agent import AgentToolbox

    runtime = _demo_runtime(tmp_path, monkeypatch)
    try:
        tools = AgentToolbox(runtime.database, runtime.config, None)  # type: ignore[arg-type]
        rich = runtime.articles.create("Rich", '<span style="color:#d24747">红</span>字')
        with pytest.raises(ValueError, match="rich formatting"):
            tools.tool_update_article({"article_id": rich["id"], "content": "新内容"})
        renamed = tools.tool_update_article({"article_id": rich["id"], "title": "Renamed"})
        assert renamed["article"]["title"] == "Renamed"
        tools.tool_append_to_article({"article_id": rich["id"], "text": "追加"})
        stored = runtime.articles.get(rich["id"])
        assert '<span style="color:#d24747">红</span>' in stored["content"]
        assert stored["content"].endswith("追加")
        plain = runtime.articles.create("Plain", "旧内容")
        tools.tool_update_article({"article_id": plain["id"], "content": "新内容"})
        assert runtime.articles.get(plain["id"])["content"] == "新内容"
        chapter = runtime.articles.add_chapter(rich["id"], "Chapter", "<b>粗体</b>")
        with pytest.raises(ValueError, match="rich formatting"):
            tools.tool_update_chapter({"chapter_id": chapter["id"], "content": "纯文本"})
    finally:
        runtime.close()


def test_backup_restores_nested_article_images_and_overwrites_conflicts(tmp_path):
    config = StoryConfig(app={"data_dir": str(tmp_path / "data")})
    database = Database(config.data_dir)
    database.initialize()
    article_dir = config.data_dir / "images" / "articles"
    article_dir.mkdir(parents=True, exist_ok=True)
    picture = article_dir / "pic.png"
    picture.write_bytes(b"OLD-ARCHIVE")
    archive = export_archive(database, config)
    picture.write_bytes(b"CHANGED-LOCAL")
    result = restore_archive(Database(config.data_dir), archive)
    assert result["ok"]
    assert picture.read_bytes() == b"OLD-ARCHIVE"
    assert not list(article_dir.glob("restored-*"))


def test_restore_rejects_newer_schema_before_replacing(tmp_path):
    config = StoryConfig(app={"data_dir": str(tmp_path / "data")})
    database = Database(config.data_dir)
    database.initialize()
    database.execute(
        "INSERT INTO articles(title, content, format, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?)",
        ("Keep", "body", "markdown", utcnow(), utcnow()),
    )
    snapshot = database.backup("future")
    connection = sqlite3.connect(snapshot)
    try:
        connection.execute("PRAGMA user_version = 999")
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(ValueError, match="newer"):
        database.restore(snapshot)
    assert database.fetch_one("SELECT title FROM articles")["title"] == "Keep"


def test_undo_on_empty_stack_does_not_mark_dirty(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    app = None
    try:
        app = _native_app(tmp_path, monkeypatch)
        app.show_page("articles")
        page = app.pages["articles"]
        page.load_article(app.runtime.articles.list()[0]["id"])
        assert not page.editor.dirty
        page.editor.undo()
        page.editor.redo()
        assert not page.editor.dirty
    finally:
        if app is not None:
            app.close()
        gc.collect()


def test_prompt_generation_failure_reenables_button(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    app = None
    try:
        app = _native_app(tmp_path, monkeypatch)
        app.show_page("prompts")
        page = app.pages["prompts"]
        errors: list[str] = []
        monkeypatch.setattr(app, "show_error", errors.append)
        from storyloom.native.widgets import set_text

        set_text(page.source, "A quiet station waits beneath the evening rain.")
        page.refresh_styles()

        def boom(*args, **kwargs):
            raise RuntimeError("provider down")

        monkeypatch.setattr(app.runtime, "generate_prompts", boom)
        page.generate()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not errors:
            app.root.update()
            time.sleep(0.02)
        app.root.update()
        assert errors == ["provider down"]
        assert "disabled" not in page.generate_button.state()
    finally:
        if app is not None:
            app.close()
        gc.collect()


def test_prompt_count_is_validated_before_work_starts(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    app = None
    try:
        app = _native_app(tmp_path, monkeypatch)
        app.show_page("prompts")
        page = app.pages["prompts"]
        errors: list[str] = []
        monkeypatch.setattr(app, "show_error", errors.append)
        from storyloom.native.widgets import set_text

        set_text(page.source, "A quiet station waits.")
        page.refresh_styles()
        page.count.set("0")
        page.generate()
        assert errors and "1" in errors[0] and "12" in errors[0]
        assert "disabled" not in page.generate_button.state()
        page.count.set("abc")
        page.generate()
        assert len(errors) == 2
    finally:
        if app is not None:
            app.close()
        gc.collect()


def test_settings_switches_workspace_between_demo_and_normal(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from storyloom.desktop.paths import working_directory

    app = None
    try:
        app = _native_app(tmp_path, monkeypatch)
        app.show_page("settings")
        settings = app.pages["settings"]
        root = working_directory()
        assert settings.candidate().app.data_dir == str(root / "demo-data")
        settings.provider.set("openai_compatible")
        settings.base_url.delete(0, "end")
        settings.base_url.insert(0, "http://127.0.0.1:11434/v1")
        settings.model.set("test-model")
        candidate = settings.candidate()
        assert candidate.app.data_dir == str(root / "data")
        assert candidate.app.demo_mode is False
    finally:
        if app is not None:
            app.close()
        gc.collect()


def test_settings_save_writes_the_explicit_config_path(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    app = None
    try:
        app = _native_app(tmp_path, monkeypatch)
        app.show_page("settings")
        settings = app.pages["settings"]
        custom = tmp_path / "custom.toml"
        app.runtime.config.source_path = custom
        settings.save()
        assert custom.is_file()
        text = custom.read_text(encoding="utf-8")
        assert "api_key_env" in text
        assert app.runtime.config.source_path == custom.resolve()
    finally:
        if app is not None:
            app.close()
        gc.collect()


def test_settings_save_autosaves_pending_article_edits(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    app = None
    try:
        app = _native_app(tmp_path, monkeypatch)
        app.show_page("articles")
        page = app.pages["articles"]
        article_id = app.runtime.articles.list()[0]["id"]
        page.load_article(article_id)
        page.editor.text.insert("end-1c", "编辑中")
        app.root.update()
        assert page.editor.dirty
        prompts: list[str] = []
        monkeypatch.setattr(
            "storyloom.native.articles.messagebox.askyesnocancel",
            lambda *args, **kwargs: prompts.append("prompted") or None,
        )
        # v3.0: switching pages auto-saves pending article edits silently, so
        # changing settings no longer needs an unsaved-changes prompt.
        app.show_page("settings")
        assert prompts == []
        assert not page.editor.dirty
        assert "编辑中" in app.runtime.articles.get(article_id)["content"]
        settings = app.pages["settings"]
        settings.language.set("en-US")
        settings.save()
        assert app.language == "en-US"
        assert "编辑中" in app.runtime.articles.get(article_id)["content"]
    finally:
        if app is not None:
            app.close()
        gc.collect()


def test_writing_save_does_not_prompt_and_edits_are_autosaved(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    app = None
    try:
        app = _native_app(tmp_path, monkeypatch)
        app.show_page("articles")
        page = app.pages["articles"]
        original_id = app.runtime.articles.list()[0]["id"]
        page.load_article(original_id)
        page.editor.text.insert("end-1c", "未保存")
        app.root.update()
        assert page.editor.dirty
        app.show_page("writing")
        # Leaving the article page persists pending edits to the database.
        assert not page.editor.dirty
        assert "未保存" in app.runtime.articles.get(original_id)["content"]
        writing = app.pages["writing"]
        monkeypatch.setattr(
            "storyloom.native.writing.simpledialog.askstring",
            lambda *args, **kwargs: "New from writing",
        )
        called: list[str] = []
        monkeypatch.setattr(
            "storyloom.native.articles.messagebox.askyesnocancel",
            lambda *args, **kwargs: called.append("prompted") or False,
        )
        from storyloom.native.widgets import set_text

        set_text(writing.source, "Source from writing")
        writing.save_article()
        app.root.update()
        assert called == []
        app.show_page("articles")
        app.root.update()
        new_id = writing.article["id"]
        assert page.current["id"] == new_id
        assert not page.editor.dirty
        assert page.tree.selection() == (f"article:{new_id}",)
    finally:
        if app is not None:
            app.close()
        gc.collect()


def test_external_chapter_deletion_clears_editor_and_save_reports_failure(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    app = None
    try:
        app = _native_app(tmp_path, monkeypatch)
        app.show_page("articles")
        page = app.pages["articles"]
        first = app.runtime.articles.list()[0]
        chapter = app.runtime.articles.add_chapter(first["id"], "Gone", "chapter body")
        page.refresh_list()
        page.load_article(first["id"], chapter)
        app.runtime.articles.delete_chapter(chapter["id"])
        page.reload_if_clean()
        assert page.current is None
        assert page.editor.dump_content() == ""
        # Saving into a node that disappeared must fail, not claim success.
        page.load_article(first["id"])
        page.editor.text.insert("end-1c", "x")
        app.root.update()
        errors: list[str] = []
        monkeypatch.setattr(app, "show_error", errors.append)
        app.runtime.articles.delete(first["id"])
        assert page.save() is False
        assert errors
        assert page.editor.dirty
    finally:
        if app is not None:
            app.close()
        gc.collect()


def test_image_task_cancellation_marks_record_failed(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    pytest.importorskip("PIL")
    from storyloom.providers.image import demo as image_demo

    runtime = _demo_runtime(tmp_path, monkeypatch)
    try:
        original_generate = image_demo.DemoImageProvider.generate

        async def slow_generate(self, payload):
            await asyncio.sleep(30)
            return await original_generate(self, payload)

        monkeypatch.setattr(image_demo.DemoImageProvider, "generate", slow_generate)
        payload = {
            "prompt_item_id": None,
            "run_id": None,
            "positive": "slow test",
            "negative": "",
            "width": 64,
            "height": 64,
            "seed": 1,
        }
        import threading

        errors: list[BaseException] = []

        def run() -> None:
            try:
                runtime.generate_image(payload)
            except BaseException as exc:
                errors.append(exc)

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            rows = runtime.images.list()
            if rows:
                break
            time.sleep(0.02)
        runtime.close()
        worker.join(timeout=3)
        rows = runtime.database.fetch_all("SELECT status, error FROM images")
        assert rows and rows[0]["status"] == "failed"
    finally:
        with __import__("contextlib").suppress(Exception):
            runtime.close()
