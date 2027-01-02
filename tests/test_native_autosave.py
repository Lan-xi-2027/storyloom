"""Native article editor autosave (v3.0).

The editor persists pending edits by itself: shortly after typing pauses, at
most a few seconds into a continuous burst, and immediately when the user
switches article, page or closes the window. Only an edit that cannot be saved
(for example an empty title) falls back to the old save/discard prompt.
"""

from __future__ import annotations

import gc
import time

import pytest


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


def _pump(app, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.root.update()
        time.sleep(0.02)
    app.root.update()


def _pump_until(app, predicate, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.root.update()
        if predicate():
            return True
        time.sleep(0.02)
    app.root.update()
    return bool(predicate())


def _fast(page, *, idle: float = 0.15, max_wait: float = 3.0, poll: int = 40) -> None:
    page.AUTOSAVE_IDLE_SECONDS = idle
    page.AUTOSAVE_MAX_WAIT_SECONDS = max_wait
    page.AUTOSAVE_POLL_MS = poll


def _autosaved_status(text: str) -> bool:
    return "自动保存" in text or "Autosaved at" in text


@pytest.fixture
def app_and_page(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    app = _native_app(tmp_path, monkeypatch)
    try:
        app.show_page("articles")
        page = app.pages["articles"]
        yield app, page
    finally:
        app.close()
        gc.collect()


def test_autosave_persists_after_typing_pause(app_and_page):
    app, page = app_and_page
    _fast(page)
    article_id = app.runtime.articles.list()[0]["id"]
    page.load_article(article_id)
    assert not page.editor.dirty
    page.editor.text.insert("end-1c", "自动保存测试")
    app.root.update()
    assert page.editor.dirty
    assert _pump_until(app, lambda: not page.editor.dirty, 3.0)
    stored = app.runtime.articles.get(article_id)
    assert stored["content"] == page.editor.dump_content()
    assert "自动保存测试" in stored["content"]
    assert _autosaved_status(app.status.get())


def test_autosave_persists_title_changes_and_updates_tree(app_and_page):
    app, page = app_and_page
    _fast(page)
    article_id = app.runtime.articles.list()[0]["id"]
    page.load_article(article_id)
    page.title.delete(0, "end")
    page.title.insert(0, "自动保存的新标题")
    assert page.editor.dirty
    assert _pump_until(app, lambda: not page.editor.dirty, 3.0)
    assert app.runtime.articles.get(article_id)["title"] == "自动保存的新标题"
    assert page.tree.item(f"article:{article_id}", "text") == "自动保存的新标题"


def test_autosave_saves_during_continuous_typing(app_and_page):
    app, page = app_and_page
    # Idle threshold is effectively disabled: only the max-wait bound can save.
    _fast(page, idle=60.0, max_wait=0.35, poll=25)
    article_id = app.runtime.articles.list()[0]["id"]
    page.load_article(article_id)
    start = time.monotonic()
    saved_mid_typing = False
    while time.monotonic() - start < 1.5:
        page.editor.text.insert("end-1c", "字")
        app.root.update()
        if not page.editor.dirty:
            saved_mid_typing = True
            break
        time.sleep(0.03)
    assert saved_mid_typing, "autosave should flush at most AUTOSAVE_MAX_WAIT_SECONDS into a burst"
    assert "字" in app.runtime.articles.get(article_id)["content"]


def test_autosave_flushes_when_switching_pages(app_and_page):
    app, page = app_and_page
    _fast(page, idle=60.0, max_wait=600.0, poll=40)
    article_id = app.runtime.articles.list()[0]["id"]
    page.load_article(article_id)
    page.editor.text.insert("end-1c", "切换页面前保存")
    app.root.update()
    assert page.editor.dirty
    app.show_page("writing")
    assert app.current_page == "writing"
    assert not page.editor.dirty
    assert "切换页面前保存" in app.runtime.articles.get(article_id)["content"]


def test_switching_article_autosaves_without_prompt(app_and_page, monkeypatch):
    app, page = app_and_page
    _fast(page, idle=60.0, max_wait=600.0, poll=40)
    calls: list[str] = []
    monkeypatch.setattr(
        "storyloom.native.articles.messagebox.askyesnocancel",
        lambda *args, **kwargs: calls.append("prompted") or None,
    )
    first_id = app.runtime.articles.list()[0]["id"]
    second = app.runtime.articles.create("Second Story", "second body")
    page.refresh_list()
    page.load_article(first_id)
    page.editor.text.insert("end-1c", "切换文章前保存")
    app.root.update()
    page.tree.selection_set(f"article:{second['id']}")
    page.select_item()
    assert calls == []
    assert page.current["id"] == second["id"]
    assert not page.editor.dirty
    assert "切换文章前保存" in app.runtime.articles.get(first_id)["content"]


def test_autosave_waits_for_missing_title_then_saves(app_and_page):
    app, page = app_and_page
    _fast(page, idle=0.1, max_wait=0.25, poll=30)
    article_id = app.runtime.articles.list()[0]["id"]
    before = app.runtime.articles.get(article_id)["content"]
    page.load_article(article_id)
    page.title.delete(0, "end")
    page.editor.text.insert("end-1c", "无标题内容")
    app.root.update()
    _pump(app, 0.6)
    assert page.editor.dirty
    assert app.runtime.articles.get(article_id)["content"] == before
    status = app.status.get()
    assert "标题" in status or "title" in status.lower()
    page.title.insert(0, "补上标题")
    assert _pump_until(app, lambda: not page.editor.dirty, 3.0)
    stored = app.runtime.articles.get(article_id)
    assert stored["title"] == "补上标题"
    assert "无标题内容" in stored["content"]


def test_autosave_failure_keeps_edits_and_does_not_pop_a_dialog(app_and_page, monkeypatch):
    app, page = app_and_page
    _fast(page, idle=60.0, max_wait=0.2, poll=30)
    article_id = app.runtime.articles.list()[0]["id"]
    page.load_article(article_id)
    app.runtime.articles.delete(article_id)
    errors: list[str] = []
    monkeypatch.setattr(app, "show_error", errors.append)
    page.editor.text.insert("end-1c", "不能丢的内容")
    app.root.update()
    _pump(app, 0.8)
    assert errors == []
    assert page.editor.dirty
    assert "不能丢的内容" in page.editor.dump_content()
    status = app.status.get()
    assert "自动保存失败" in status or "Autosave failed" in status


def test_reload_if_clean_skips_identical_autosaved_content(app_and_page, monkeypatch):
    app, page = app_and_page
    _fast(page, idle=0.1, max_wait=0.2, poll=30)
    article_id = app.runtime.articles.list()[0]["id"]
    page.load_article(article_id)
    page.editor.text.insert("end-1c", "已自动保存")
    app.root.update()
    assert _pump_until(app, lambda: not page.editor.dirty, 3.0)
    reloads: list[str] = []
    monkeypatch.setattr(page, "_load_node", lambda node: reloads.append(node))
    # Nothing changed in storage: no reload, so the cursor and undo history survive.
    page.reload_if_clean()
    assert reloads == []
    # An external edit that differs from the editor is still picked up.
    app.runtime.articles.update(article_id, "外部标题", "外部内容")
    page.reload_if_clean()
    assert reloads == [f"article:{article_id}"]
