"""Native AI assistant page, navigation, demo chain, history, and delete tests."""

from __future__ import annotations

import asyncio
import gc
import threading
import time

import pytest

from storyloom.desktop.config import desktop_config
from storyloom.native.runtime import NativeRuntime

AGENT_KEYS = (
    "nav.agent",
    "agent.title",
    "agent.subtitle",
    "agent.newChat",
    "agent.sessions",
    "agent.untitled",
    "agent.article",
    "agent.noArticle",
    "agent.placeholder",
    "agent.send",
    "agent.stop",
    "agent.you",
    "agent.assistant",
    "agent.thinking",
    "agent.toolCall",
    "agent.toolDone",
    "agent.toolFailed",
    "agent.toolArgs",
    "agent.toolResult",
    "agent.cancelled",
    "agent.error",
    "agent.deleteConfirm",
    "agent.deleteSession",
    "agent.done",
    "agent.emptyInput",
    "agent.imagesGenerated",
    "agent.empty",
    "agent.emptyHint",
    "agent.suggest1",
    "agent.suggest2",
    "agent.suggest3",
)


def demo_native(tmp_path, monkeypatch) -> NativeRuntime:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    return NativeRuntime(desktop_config(demo=True))


def create_root(scaling: float | None = None):
    """Create a Tk root; retry because the bundled Tcl runtime can fail to load once."""
    import tkinter as tk

    last: Exception | None = None
    for _attempt in range(5):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            last = exc
            time.sleep(0.05)
            continue
        if scaling is not None:
            root.tk.call("tk", "scaling", scaling)
        root.focus_force = lambda: None
        return root
    raise last


def make_app(tmp_path, monkeypatch):
    from storyloom.native.app import NativeApplication

    runtime = demo_native(tmp_path, monkeypatch)
    config = runtime.config
    runtime.close()
    root = create_root(96 / 72)
    return NativeApplication(config, root=root)


def wait_until(root, condition, timeout: float = 60.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        root.update()
        if condition():
            return True
        time.sleep(0.05)
    root.update()
    return condition()


def transcript_text(page) -> str:
    return page.transcript.get("1.0", "end")


def test_native_agent_page_registers_navigation_and_translates(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from storyloom.native.agent import AgentPage
    from storyloom.native.i18n import TEXT, translate
    from storyloom.native.widgets import NAV_ITEMS

    for key in AGENT_KEYS:
        assert key in TEXT, key
        for language in ("en-US", "zh-CN"):
            assert translate(key, language) != key, (key, language)
    entry = next(item for item in NAV_ITEMS if item[0] == "agent")
    assert entry == ("agent", "◆", "nav.agent")
    names = [item[0] for item in NAV_ITEMS]
    assert names.index("agent") == names.index("writing") + 1

    app = make_app(tmp_path, monkeypatch)
    try:
        app.root.withdraw()
        page = app.pages["agent"]
        assert isinstance(page, AgentPage)
        assert app.PAGE_CLASSES["agent"] is AgentPage
        assert "agent" in app.nav_items
        assert app.nav_buttons["agent"]["text"] == app.t("nav.agent")
        for attribute in (
            "session_list",
            "new_button",
            "delete_button",
            "article_picker",
            "transcript",
            "input_box",
            "send_button",
            "stop_button",
            "sessions",
            "current_session_id",
            "generating",
            "cancel_event",
        ):
            assert hasattr(page, attribute), attribute
        assert page.sessions == []
        assert page.current_session_id is None
        assert page.generating is False
        assert isinstance(page.cancel_event, threading.Event)
        assert page.stop_button.instate(["disabled"])
        assert page.send_button.instate(["!disabled"])

        app.show_page("agent")
        app.root.update()
        values = list(page.article_picker.cget("values"))
        assert values[0] == page.t("agent.noArticle")
        assert page.article_picker.get() == page.t("agent.noArticle")
        assert values[1:] == [article["title"] for article in app.runtime.articles.list()]
        assert page.t("agent.empty") in transcript_text(page)

        app.runtime.articles.create("A Brand New Article", "Body text.")
        page.on_show()
        app.root.update()
        assert "A Brand New Article" in list(page.article_picker.cget("values"))
        app.refresh_data()
    finally:
        app.close()
        gc.collect()


def test_native_agent_navigation_visible_at_minimum_height(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    app = make_app(tmp_path, monkeypatch)
    try:
        root = app.root
        root.geometry("1080x700+20+20")
        root.update_idletasks()
        root.update()
        assert "agent" in app.nav_items
        assert app.nav_buttons["agent"]["text"] == app.t("nav.agent")
        footer = app.navigation.winfo_children()[-1]
        footer_top = footer.winfo_rooty() - root.winfo_rooty()
        for name, button in app.nav_items.items():
            assert button.winfo_ismapped(), name
            top = button.winfo_rooty() - root.winfo_rooty()
            bottom = top + button.winfo_height()
            assert top >= 0, name
            assert bottom <= root.winfo_height(), name
            assert bottom <= footer_top, name
        app.show_page("agent")
        root.update_idletasks()
        root.update()
        page = app.pages["agent"]
        for attribute in (
            "session_list",
            "new_button",
            "delete_button",
            "article_picker",
            "transcript",
            "input_box",
            "send_button",
        ):
            widget = getattr(page, attribute)
            assert widget.winfo_ismapped(), attribute
            assert widget.winfo_width() > 1 and widget.winfo_height() > 1, attribute
    finally:
        app.close()
        gc.collect()


@pytest.mark.parametrize("scaling", [2.0, 192 / 72])
def test_native_agent_navigation_visible_at_high_dpi(tmp_path, monkeypatch, scaling):
    pytest.importorskip("tkinter")
    from storyloom.native.app import NativeApplication

    runtime = demo_native(tmp_path, monkeypatch)
    config = runtime.config
    runtime.close()
    app = None
    try:
        root = create_root(scaling)
        app = NativeApplication(config, root=root)
        root.geometry("1080x700+20+20")
        app.show_page("agent")
        root.update_idletasks()
        root.update()
        assert app.nav_buttons["agent"]["text"] == app.t("nav.agent")
        footer = app.navigation.winfo_children()[-1]
        footer_top = footer.winfo_rooty() - root.winfo_rooty()
        for name, button in app.nav_items.items():
            assert button.winfo_ismapped(), name
            top = button.winfo_rooty() - root.winfo_rooty()
            bottom = top + button.winfo_height()
            assert top >= 0, name
            assert bottom <= root.winfo_height(), name
            assert bottom <= footer_top, name
        page = app.pages["agent"]
        for attribute in ("send_button", "stop_button", "input_box", "transcript"):
            widget = getattr(page, attribute)
            assert widget.winfo_ismapped(), attribute
            assert (
                widget.winfo_rooty() + widget.winfo_height()
                <= root.winfo_rooty() + root.winfo_height()
            ), attribute
    finally:
        if app is not None:
            app.close()
        gc.collect()


def test_native_agent_demo_send_chain_persists_and_renders_tools(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    app = make_app(tmp_path, monkeypatch)
    try:
        root = app.root
        root.geometry("1200x800+20+20")
        app.show_page("agent")
        root.update()
        page = app.pages["agent"]
        assert len(list(page.article_picker.cget("values"))) >= 2
        page.article_picker.current(1)
        article_id = page._article_id()
        assert article_id is not None
        page.input_box.insert("1.0", "给这篇文章配一张插画")
        page.send()
        assert page.generating is True
        assert page.send_button.instate(["disabled"])
        assert page.stop_button.instate(["!disabled"])
        assert page.input_box.get("1.0", "end-1c") == ""
        assert wait_until(root, lambda: not page.generating), "demo agent chain timed out"
        root.update()

        text = transcript_text(page)
        assert "给这篇文章配一张插画" in text
        assert page.t("agent.you") in text
        assert page.t("agent.assistant") in text
        call_prefix = page.t("agent.toolCall").split("{")[0].strip()
        assert call_prefix in text
        assert page.t("agent.toolDone") in text
        image_prefix, image_suffix = page.t("agent.imagesGenerated").split("{count}")
        assert image_prefix in text and image_suffix in text
        assert "generate_images" in text
        assert page.generating is False
        assert page.send_button.instate(["!disabled"])
        assert page.stop_button.instate(["disabled"])
        assert app.status.get() == page.t("agent.done")

        sessions = app.runtime.agent_sessions()
        assert sessions
        assert page.current_session_id == sessions[0]["id"]
        assert sessions[0]["title"] == "给这篇文章配一张插画"
        assert page.session_list.size() == len(sessions)
        assert page.session_list.get(0) == sessions[0]["title"]
        session = app.runtime.agent_session(page.current_session_id)
        assert session is not None
        assert session["messages"]
        assert any(item["id"] == page.current_session_id for item in page.sessions)
        assert page.session_list.curselection() == (0,)
        assert app.runtime.images.list()
    finally:
        app.close()
        gc.collect()


def test_native_agent_open_session_renders_history_and_restores_article(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    app = make_app(tmp_path, monkeypatch)
    try:
        root = app.root
        root.geometry("1200x800+20+20")
        runtime = app.runtime
        article = runtime.articles.list()[0]
        session = runtime.create_agent_session(title="历史会话", article_id=article["id"])

        async def collect() -> list[dict]:
            return [
                event
                async for event in runtime.agent_reply(
                    session["id"], "给这篇文章配一张插画", article["id"]
                )
            ]

        events = asyncio.run(collect())
        assert any(event.get("type") == "tool_call" for event in events)
        assert any(event.get("type") == "done" for event in events)

        app.show_page("agent")
        root.update()
        page = app.pages["agent"]
        page.refresh_sessions()
        root.update()
        assert page.session_list.size() == 1
        assert page.session_list.get(0) == "历史会话"
        page.open_session(session["id"])
        root.update()
        assert page.current_session_id == session["id"]
        assert page.article_picker.current() == 1
        assert page._article_id() == article["id"]
        text = transcript_text(page)
        assert "给这篇文章配一张插画" in text
        assert page.t("agent.you") in text
        assert page.t("agent.assistant") in text
        assert page.t("agent.toolDone") in text
        assert "generate_images" in text

        page.new_session()
        root.update()
        assert page.current_session_id is None
        assert page.t("agent.empty") in transcript_text(page)
        assert page.session_list.curselection() == ()

        page.open_session(session["id"])
        root.update()
        assert page.current_session_id == session["id"]
        assert "给这篇文章配一张插画" in transcript_text(page)
        assert page.article_picker.current() == 1

        page.session_list.selection_clear(0, "end")
        page.session_list.selection_set(0)
        page.session_list.event_generate("<<ListboxSelect>>")
        root.update()
        assert page.current_session_id == session["id"]
    finally:
        app.close()
        gc.collect()


def test_native_agent_delete_session_confirms_and_refreshes(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from storyloom.native import agent as native_agent

    app = make_app(tmp_path, monkeypatch)
    try:
        root = app.root
        root.geometry("1200x800+20+20")
        runtime = app.runtime
        session = runtime.create_agent_session(title="待删除会话")
        app.show_page("agent")
        root.update()
        page = app.pages["agent"]
        page.refresh_sessions()
        page.open_session(session["id"])
        root.update()
        assert page.session_list.size() == 1
        prompts: list[tuple] = []
        monkeypatch.setattr(
            native_agent.messagebox,
            "askyesno",
            lambda title, message, **kwargs: prompts.append((title, message)) or False,
        )
        page.delete_session()
        assert prompts
        assert "待删除会话" in prompts[0][1]
        assert runtime.agent_sessions()
        assert page.current_session_id == session["id"]

        monkeypatch.setattr(
            native_agent.messagebox,
            "askyesno",
            lambda title, message, **kwargs: prompts.append((title, message)) or True,
        )
        page.delete_session()
        root.update()
        assert runtime.agent_sessions() == []
        assert page.session_list.size() == 0
        assert page.current_session_id is None
        assert page.sessions == []
        assert page.t("agent.empty") in transcript_text(page)
    finally:
        app.close()
        gc.collect()


def test_native_agent_empty_input_and_new_session(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from storyloom.native.widgets import get_text, set_text

    app = make_app(tmp_path, monkeypatch)
    try:
        root = app.root
        root.geometry("1200x800+20+20")
        app.show_page("agent")
        root.update()
        page = app.pages["agent"]
        errors: list[str] = []
        monkeypatch.setattr(app, "show_error", lambda message: errors.append(message))
        page.send()
        assert errors == [page.t("agent.emptyInput")]
        assert page.generating is False

        page._use_suggestion(page.t("agent.suggest1"))
        assert get_text(page.input_box) == page.t("agent.suggest1")
        assert page.send_button.instate(["!disabled"])
        set_text(page.input_box, "   ")
        errors.clear()
        page.send()
        assert errors == [page.t("agent.emptyInput")]
        assert app.runtime.agent_sessions() == []
        assert page.generating is False
        page.new_session()
        root.update()
        assert page.current_session_id is None
        assert page.t("agent.empty") in transcript_text(page)
        assert app.current_page == "agent"
    finally:
        app.close()
        gc.collect()


def test_native_agent_background_failure_resets_buttons(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    app = make_app(tmp_path, monkeypatch)
    try:
        root = app.root
        root.geometry("1200x800+20+20")
        app.show_page("agent")
        root.update()
        page = app.pages["agent"]

        async def broken_reply(*_args, **_kwargs):
            raise RuntimeError("agent exploded")
            yield {}  # pragma: no cover - generator marker

        monkeypatch.setattr(app.runtime, "agent_reply", broken_reply)
        errors: list[str] = []
        monkeypatch.setattr(app, "show_error", lambda message: errors.append(message))
        page.input_box.insert("1.0", "trigger a failure")
        page.send()
        assert page.generating is True
        assert wait_until(root, lambda: not page.generating), "failure path did not settle"
        root.update()
        assert errors and "agent exploded" in errors[0]
        assert page.send_button.instate(["!disabled"])
        assert page.stop_button.instate(["disabled"])
        assert page.generating is False
        assert page.t("agent.you") in transcript_text(page)
    finally:
        app.close()
        gc.collect()


def test_native_agent_batches_deltas_and_syncs_tool_results(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    app = make_app(tmp_path, monkeypatch)
    try:
        root = app.root
        root.geometry("1200x800+20+20")
        app.show_page("agent")
        root.update()
        page = app.pages["agent"]

        # Consecutive deltas stay buffered until the flush tick or a non-delta event.
        page._handle_event({"type": "delta", "text": "第一段"})
        page._handle_event({"type": "delta", "text": "第二段"})
        assert "第一段第二段" not in transcript_text(page)
        page._flush_deltas_now()
        assert "第一段第二段" in transcript_text(page)

        page._handle_event(
            {
                "type": "tool_call",
                "id": "c1",
                "name": "create_character",
                "arguments": {"name": "蓝晞", "role": "主角"},
            }
        )
        text = transcript_text(page)
        assert "create_character" in text
        assert "name=蓝晞" in text

        calls: list[tuple[str, bool]] = []
        monkeypatch.setattr(
            app,
            "after_agent_tool",
            lambda name, ok: calls.append((name, ok)),
            raising=False,
        )
        refreshed: list[bool] = []
        original_refresh = page.refresh_articles

        def tracked_refresh() -> None:
            refreshed.append(True)
            original_refresh()

        monkeypatch.setattr(page, "refresh_articles", tracked_refresh)
        page._handle_event(
            {
                "type": "tool_result",
                "id": "c1",
                "name": "create_character",
                "ok": True,
                "result": {"character": {"id": 7, "name": "蓝晞"}},
                "changed": "characters",
            }
        )
        assert calls == [("create_character", True)]
        assert refreshed == []
        text = transcript_text(page)
        assert page.t("agent.toolDone") in text
        assert "#7 蓝晞" in text

        page._handle_event(
            {
                "type": "tool_result",
                "id": "c2",
                "name": "append_to_article",
                "ok": True,
                "result": {"article": {"id": 1, "title": "新标题"}},
                "changed": "articles",
            }
        )
        assert calls[-1] == ("append_to_article", True)
        assert refreshed == [True]
        assert "append_to_article" in transcript_text(page)

        page._handle_event(
            {
                "type": "tool_result",
                "id": "c3",
                "name": "read_article",
                "ok": False,
                "result": {"error": "Article 99 was not found."},
            }
        )
        assert calls[-1] == ("read_article", False)
        text = transcript_text(page)
        assert page.t("agent.toolFailed") in text
        assert "Article 99 was not found." in text
    finally:
        app.close()
        gc.collect()
