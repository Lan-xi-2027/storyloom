"""Performance guards for the native desktop query, refresh, and streaming paths."""

from __future__ import annotations

import gc
import time
from typing import Any

import pytest

from storyloom.db import Database
from storyloom.desktop.config import desktop_config
from storyloom.native.runtime import NativeRuntime
from storyloom.native.writing import TOKEN_FLUSH_MS, WritingPage
from storyloom.services.articles import ArticleService
from storyloom.services.characters import CharacterService


def make_services(tmp_path) -> tuple[ArticleService, CharacterService]:
    database = Database(tmp_path / "data")
    database.initialize()
    return ArticleService(database), CharacterService(database)


def demo_native(tmp_path, monkeypatch) -> NativeRuntime:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    return NativeRuntime(desktop_config(demo=True))


def test_article_list_tree_omits_bodies_and_orders_chapters(tmp_path):
    articles, _characters = make_services(tmp_path)
    first = articles.create("First Story", "body one", "markdown")
    second = articles.create("Second Story", "needle body", "text")
    articles.add_chapter(first["id"], "Arrival", "chapter body one")
    departure = articles.add_chapter(first["id"], "Departure", "chapter body two")
    chapters = articles.get(first["id"])["chapters"]
    articles.db.execute("UPDATE chapters SET position = 2 WHERE id = ?", (chapters[0]["id"],))
    articles.db.execute("UPDATE chapters SET position = 1 WHERE id = ?", (departure["id"],))
    articles.db.execute(
        "UPDATE articles SET updated_at = ? WHERE id = ?",
        ("2026-01-02T00:00:00+00:00", first["id"]),
    )
    articles.db.execute(
        "UPDATE articles SET updated_at = ? WHERE id = ?",
        ("2026-01-03T00:00:00+00:00", second["id"]),
    )

    tree = articles.list_tree()
    assert [item["id"] for item in tree] == [second["id"], first["id"]]
    assert set(tree[0]) == {"id", "title", "format", "updated_at", "chapters"}
    assert tree[0]["title"] == "Second Story"
    assert tree[0]["format"] == "text"
    assert tree[0]["chapters"] == []
    assert set(tree[1]["chapters"][0]) == {"id", "title", "position"}
    assert [chapter["title"] for chapter in tree[1]["chapters"]] == ["Departure", "Arrival"]
    assert [chapter["position"] for chapter in tree[1]["chapters"]] == [1, 2]
    for item in tree:
        assert "content" not in item
        assert "excerpt" not in item
        for chapter in item["chapters"]:
            assert "content" not in chapter

    matching = articles.list_tree("needle")
    assert [item["id"] for item in matching] == [second["id"]]
    assert [item["id"] for item in articles.list_tree("First")] == [first["id"]]
    assert articles.list_tree("no-such-text") == []
    # The original API keeps returning excerpts and bodies for existing callers.
    assert articles.list()[0]["excerpt"] == "needle body"
    assert articles.get(first["id"])["content"] == "body one"


def test_character_list_brief_is_light_and_filters_like_list(tmp_path):
    _articles, characters = make_services(tmp_path)
    long_profile = "long profile text " * 150
    created = [
        characters.create(
            {
                "name": "蓝晞",
                "aliases": "晞晞",
                "role": "摄影师",
                "summary": "summary-alpha",
                "appearance": long_profile,
                "personality": long_profile,
            }
        ),
        characters.create(
            {
                "name": "蓝晓",
                "aliases": "晓晓",
                "role": "警员",
                "summary": "summary-beta",
                "background": long_profile,
            }
        ),
        characters.create(
            {
                "name": "巴雅",
                "aliases": "小雅",
                "role": "司机",
                "summary": "alpha-beta",
                "notes": long_profile,
            }
        ),
    ]
    briefs = characters.list_brief()
    assert [item["id"] for item in briefs] == [item["id"] for item in characters.list()]
    assert {item["id"] for item in briefs} == {item["id"] for item in created}
    for brief in briefs:
        assert set(brief) == {"id", "name", "role", "aliases", "updated_at"}
        assert long_profile not in str(brief)
    for query in ("蓝", "小雅", "摄影师", "alpha", "beta", "no-such-character"):
        assert [item["id"] for item in characters.list_brief(query)] == [
            item["id"] for item in characters.list(query)
        ]


def test_runtime_exposes_lightweight_queries(tmp_path, monkeypatch):
    runtime = demo_native(tmp_path, monkeypatch)
    try:
        tree = runtime.articles_tree()
        assert tree and tree[0]["title"] == "The Last Train to Bellweather"
        assert tree[0]["chapters"][0]["title"] == "The Empty Platform"
        assert "content" not in tree[0]
        assert "content" not in tree[0]["chapters"][0]
        assert [item["id"] for item in runtime.articles_tree("Bellweather")] == [tree[0]["id"]]
        assert runtime.articles_tree("no-such-article") == []

        runtime.characters.create({"name": "Mara", "role": "Traveler"})
        briefs = runtime.character_briefs()
        assert [item["name"] for item in briefs] == ["Mara"]
        assert set(briefs[0]) == {"id", "name", "role", "aliases", "updated_at"}
        assert len(runtime.character_briefs("Traveler")) == 1
    finally:
        runtime.close()


def test_native_articles_refresh_list_uses_lightweight_tree(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from storyloom.native.app import NativeApplication

    runtime = demo_native(tmp_path, monkeypatch)
    config = runtime.config
    runtime.close()
    app = None
    try:
        app = NativeApplication(config)
        app.root.withdraw()
        runtime = app.runtime
        first = runtime.articles.list()[0]
        second = runtime.articles.create("Second Story", "second body")
        two = runtime.articles.add_chapter(second["id"], "Chapter Two", "chapter body")
        three = runtime.articles.add_chapter(second["id"], "Chapter Three", "chapter body")
        runtime.database.execute(
            "UPDATE articles SET updated_at = ? WHERE id = ?",
            ("2026-12-31T12:00:01+00:00", first["id"]),
        )
        runtime.database.execute(
            "UPDATE articles SET updated_at = ? WHERE id = ?",
            ("2026-12-31T12:00:02+00:00", second["id"]),
        )
        page = app.pages["articles"]
        calls: list[int] = []
        original_get = runtime.articles.get

        def tracked_get(article_id: int) -> dict[str, Any] | None:
            calls.append(article_id)
            return original_get(article_id)

        monkeypatch.setattr(runtime.articles, "get", tracked_get)
        page.search.delete(0, "end")
        page.refresh_list()
        assert calls == []
        children = page.tree.get_children()
        assert list(children) == [f"article:{second['id']}", f"article:{first['id']}"]
        assert page.tree.item(children[0], "text") == "Second Story"
        assert list(page.tree.get_children(children[0])) == [
            f"chapter:{two['id']}",
            f"chapter:{three['id']}",
        ]
        assert page.tree.item(f"chapter:{two['id']}", "text") == "  Chapter Two"
        first_chapters = page.tree.get_children(children[1])
        assert len(first_chapters) == 1
        assert page.tree.item(first_chapters[0], "text") == "  The Empty Platform"
        assert page.count_label.cget("text") == page.t("library.count").format(count=2)

        page.search.insert(0, "Second")
        page.refresh_list()
        assert list(page.tree.get_children()) == [f"article:{second['id']}"]
        assert page.count_label.cget("text") == page.t("library.count").format(count=1)
        page.search.delete(0, "end")

        page.refresh_list(first["id"])
        assert page.tree.selection() == (f"article:{first['id']}",)
        assert calls == []
    finally:
        if app is not None:
            app.close()
        gc.collect()


class _FakeOutput:
    def __init__(self) -> None:
        self.inserts: list[tuple[str, str]] = []
        self.sees: list[str] = []

    def insert(self, index: str, text: str) -> None:
        self.inserts.append((index, text))

    def see(self, index: str) -> None:
        self.sees.append(index)


class _FakeWritingPage:
    _append_token = WritingPage._append_token
    _scheduled_flush = WritingPage._scheduled_flush
    _cancel_flush = WritingPage._cancel_flush
    _flush_tokens = WritingPage._flush_tokens

    def __init__(self) -> None:
        self._pending_tokens: list[str] = []
        self._flush_job: str | None = None
        self._closed = False
        self.output = _FakeOutput()
        self.jobs: dict[str, tuple[int, Any]] = {}
        self.cancelled: list[str] = []
        self._next_job = 0

    def after(self, delay: int, callback: Any) -> str:
        self._next_job += 1
        job = f"job-{self._next_job}"
        self.jobs[job] = (delay, callback)
        return job

    def after_cancel(self, job: str) -> None:
        self.cancelled.append(job)
        self.jobs.pop(job, None)


def test_writing_buffers_tokens_and_flushes_them_in_one_batch():
    page = _FakeWritingPage()
    for token in ("Hel", "lo", ", ", "world", "!"):
        page._append_token(token)
    assert page.output.inserts == []
    assert page.output.sees == []
    assert len(page.jobs) == 1
    (job, (delay, callback)) = next(iter(page.jobs.items()))
    page.jobs.pop(job)
    assert delay == TOKEN_FLUSH_MS
    assert page._pending_tokens == ["Hel", "lo", ", ", "world", "!"]

    callback()
    assert page.output.inserts == [("end", "Hello, world!")]
    assert page.output.sees == ["end"]
    assert page._flush_job is None
    assert page._pending_tokens == []

    # An explicit flush (generation finished or cancelled) cancels the pending timer.
    page._append_token("tail")
    assert len(page.jobs) == 1
    pending_job = next(iter(page.jobs))
    page._flush_tokens()
    assert pending_job in page.cancelled
    assert page.output.inserts[-1] == ("end", "tail")
    assert page.jobs == {}


def test_native_writing_flush_inserts_buffered_tokens(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from storyloom.native.app import NativeApplication
    from storyloom.native.widgets import get_text

    runtime = demo_native(tmp_path, monkeypatch)
    config = runtime.config
    runtime.close()
    app = None
    try:
        app = NativeApplication(config)
        app.root.withdraw()
        page = app.pages["writing"]
        page.output.delete("1.0", "end")
        page._append_token("第一段")
        page._append_token("第二段")
        assert get_text(page.output) == ""
        page._flush_tokens()
        assert get_text(page.output) == "第一段第二段"

        page._append_token("尾巴")
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and get_text(page.output) != "第一段第二段尾巴":
            app.root.update()
            time.sleep(0.01)
        assert get_text(page.output) == "第一段第二段尾巴"
    finally:
        if app is not None:
            app.close()
        gc.collect()


def test_relations_layout_is_cached_when_graph_is_unchanged():
    from storyloom.native.relations import RelationsPage

    class Probe:
        _layout_normalized = RelationsPage._layout_normalized

        def __init__(self, nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> None:
            self.nodes = nodes
            self.edges = edges
            self._layout_key: tuple[Any, ...] | None = None
            self._layout_cache: dict[int, tuple[float, float]] = {}
            self.computes = 0

        def _compute_layout(
            self, ids: list[int], pairs: list[tuple[int, int]]
        ) -> dict[int, tuple[float, float]]:
            self.computes += 1
            return RelationsPage._compute_layout(self, ids, pairs)

    nodes = [{"id": index, "name": f"n{index}"} for index in range(1, 6)]
    edges = [{"id": index, "source_id": index, "target_id": index + 1} for index in range(1, 5)]
    probe = Probe(nodes, edges)
    first = probe._layout_normalized()
    second = probe._layout_normalized()
    assert first == second
    assert probe.computes == 1
    assert set(first) == {1, 2, 3, 4, 5}

    probe.nodes = [*nodes, {"id": 6, "name": "n6"}]
    grown = probe._layout_normalized()
    assert probe.computes == 2
    assert set(grown) == {1, 2, 3, 4, 5, 6}

    # Edge label edits do not change the force layout, so the cached positions are reused.
    probe.edges = [dict(edge, label="改名") for edge in edges]
    assert probe._layout_normalized() == grown
    assert probe.computes == 2
