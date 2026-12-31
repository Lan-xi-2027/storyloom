"""Native relationship-network page, AI organize flow, and high-DPI visibility tests."""

from __future__ import annotations

import gc
import time
from types import SimpleNamespace

import pytest

from storyloom.desktop.config import desktop_config
from storyloom.native.runtime import NativeRuntime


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


def test_native_relations_page_exists_and_handles_empty_network(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    app = make_app(tmp_path, monkeypatch)
    try:
        app.root.withdraw()
        page = app.pages["relations"]
        assert app.PAGE_CLASSES["relations"] is type(page)
        assert "relations" in app.nav_items
        app.show_page("relations")
        app.root.update_idletasks()
        page.refresh()
        assert page.nodes == []
        assert page.edges == []
        assert page.relation_tree.get_children() == ()
        assert page.canvas.find_withtag("node") == ()
        empty_items = page.canvas.find_all()
        assert empty_items
        assert page.t("relations.empty") in page.canvas.itemcget(empty_items[0], "text")
        app.refresh_data()
        assert page.nodes == []
    finally:
        app.close()
        gc.collect()


def test_native_relations_navigation_visible_at_minimum_height(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    app = make_app(tmp_path, monkeypatch)
    try:
        root = app.root
        root.geometry("1080x700+20+20")
        root.update_idletasks()
        root.update()
        assert "relations" in app.nav_items
        assert app.nav_buttons["relations"]["text"] == app.t("nav.relations")
        footer = app.navigation.winfo_children()[-1]
        footer_top = footer.winfo_rooty() - root.winfo_rooty()
        for name, button in app.nav_items.items():
            assert button.winfo_ismapped(), name
            top = button.winfo_rooty() - root.winfo_rooty()
            bottom = top + button.winfo_height()
            assert top >= 0, name
            assert bottom <= root.winfo_height(), name
            assert bottom <= footer_top, name
    finally:
        app.close()
        gc.collect()


def test_native_relations_navigation_visible_at_200_percent_dpi(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from storyloom.native.app import NativeApplication

    runtime = demo_native(tmp_path, monkeypatch)
    config = runtime.config
    runtime.close()
    root = create_root(192 / 72)
    app = None
    try:
        app = NativeApplication(config, root=root)
        root.geometry("1080x700+20+20")
        root.update_idletasks()
        root.update()
        assert app.nav_buttons["relations"]["text"] == app.t("nav.relations")
        for name, button in app.nav_items.items():
            assert button.winfo_ismapped(), name
            top = button.winfo_rooty() - root.winfo_rooty()
            bottom = top + button.winfo_height()
            assert top >= 0, name
            assert bottom <= root.winfo_height(), name
    finally:
        if app is not None:
            app.close()
        gc.collect()


def test_native_relations_add_select_and_delete(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from storyloom.native import relations as native_relations

    app = make_app(tmp_path, monkeypatch)
    try:
        root = app.root
        root.geometry("1200x800+20+20")
        runtime = app.runtime
        first = runtime.characters.create({"name": "蓝晞"})
        second = runtime.characters.create({"name": "蓝晓"})
        third = runtime.characters.create({"name": "巴雅"})
        app.show_page("relations")
        page = app.pages["relations"]
        root.update()

        relation = runtime.create_character_relation(
            {
                "source_id": second["id"],
                "target_id": first["id"],
                "label": "双胞胎妹妹",
                "detail": "蓝晓是蓝晞的双胞胎妹妹。",
            }
        )
        runtime.create_character_relation(
            {
                "source_id": third["id"],
                "target_id": first["id"],
                "label": "朋友",
                "detail": "巴雅是蓝晞的朋友。",
            }
        )
        page.refresh()
        root.update()
        assert len(page.nodes) == 3
        assert len(page.edges) == 2
        rows = page.relation_tree.get_children()
        assert len(rows) == 2
        assert len(page.canvas.find_withtag("node")) == 3
        assert len(page.canvas.find_withtag("edge")) == 2
        values = [list(page.relation_tree.item(row, "values")) for row in rows]
        assert ["蓝晓", "双胞胎妹妹", "蓝晞"] in values

        page.relation_tree.selection_set(str(relation["id"]))
        page._on_relation_select()
        assert "蓝晓是蓝晞的双胞胎妹妹" in page.detail_label.cget("text")

        x, y = page.node_positions[second["id"]]
        page.canvas.event_generate("<Button-1>", x=int(x), y=int(y))
        root.update()
        assert page.selected_node == second["id"]
        assert page.canvas.bind("<Double-Button-1>")
        page._on_canvas_double_click(SimpleNamespace(x=int(x), y=int(y)))
        root.update()
        assert app.current_page == "characters"
        assert app.pages["characters"].tree.selection() == (str(second["id"]),)

        app.show_page("relations")
        root.update()
        page.relation_tree.selection_set(str(relation["id"]))
        monkeypatch.setattr(native_relations.messagebox, "askyesno", lambda *args, **kwargs: True)
        page.delete_relationship()
        root.update()
        assert len(page.edges) == 1
        assert len(page.relation_tree.get_children()) == 1
        assert len(page.canvas.find_withtag("edge")) == 1
        assert runtime.characters_network()["edges"][0]["label"] == "朋友"
    finally:
        app.close()
        gc.collect()


def test_native_relations_ai_extract_demo_roster(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from storyloom.native import relations as native_relations

    app = make_app(tmp_path, monkeypatch)
    try:
        root = app.root
        root.geometry("1200x800+20+20")
        runtime = app.runtime
        article = runtime.articles.list()[0]
        items = runtime.extract_characters(
            runtime.articles.get(article["id"])["content"], article["id"]
        )
        assert [item["name"] for item in items] == ["Mara", "The Porter"]
        app.show_page("relations")
        page = app.pages["relations"]
        root.update()
        infos: list[tuple] = []
        monkeypatch.setattr(
            native_relations.messagebox,
            "showinfo",
            lambda *args, **kwargs: infos.append(args),
        )
        monkeypatch.setattr(page, "run_background", lambda work, done, **kwargs: done(work()))
        page.extract_relations()
        root.update()
        assert len(page.edges) == 1
        assert page.edges[0]["source"] == "ai"
        assert page.edges[0]["source_name"] == "Mara"
        assert page.edges[0]["target_name"] == "The Porter"
        assert len(page.relation_tree.get_children()) == 1
        assert len(page.canvas.find_withtag("node")) == 2
        assert len(page.canvas.find_withtag("edge")) == 1
        assert infos
        assert "1" in infos[0][1]
    finally:
        app.close()
        gc.collect()


def test_native_relations_organize_merges_only_proposed_groups(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from storyloom.native import relations as native_relations

    app = make_app(tmp_path, monkeypatch)
    try:
        root = app.root
        root.geometry("1200x800+20+20")
        runtime = app.runtime
        created = {
            "阿绫": runtime.characters.create({"name": "阿绫"}),
            "天依": runtime.characters.create({"name": "天依"}),
            "乐正绫": runtime.characters.create({"name": "乐正绫", "aliases": "阿绫"}),
            "洛天依": runtime.characters.create({"name": "洛天依", "aliases": "天依"}),
            "蓝晞": runtime.characters.create({"name": "蓝晞"}),
            "蓝汐": runtime.characters.create({"name": "蓝汐"}),
        }
        runtime.create_character_relation(
            {
                "source_id": created["阿绫"]["id"],
                "target_id": created["天依"]["id"],
                "label": "朋友",
                "detail": "两人一起旅行。",
            }
        )
        app.show_page("relations")
        root.update()
        page = app.pages["relations"]
        result = {
            "groups": [
                {
                    "keep_id": created["乐正绫"]["id"],
                    "keep_name": "乐正绫",
                    "merge_ids": [created["阿绫"]["id"]],
                    "merge_names": ["阿绫"],
                    "reason": "阿绫是乐正绫的常用昵称",
                },
                {
                    "keep_id": created["洛天依"]["id"],
                    "keep_name": "洛天依",
                    "merge_ids": [created["天依"]["id"]],
                    "merge_names": ["天依"],
                    "reason": "天依是洛天依的常用昵称",
                },
            ],
            "queries": [],
            "lookups": [],
            "characters": 6,
        }
        confirmations: list[str] = []
        monkeypatch.setattr(
            native_relations.messagebox,
            "askyesno",
            lambda title, message, **kwargs: confirmations.append(message) or True,
        )
        removed = page.apply_organize(result)
        root.update()
        assert removed == 2
        remaining = {character["name"]: character for character in runtime.characters.list()}
        assert len(remaining) == 4
        assert "阿绫" not in remaining
        assert "天依" not in remaining
        assert "乐正绫" in remaining and "洛天依" in remaining
        assert "蓝晞" in remaining and "蓝汐" in remaining
        assert remaining["蓝晞"]["id"] == created["蓝晞"]["id"]
        assert remaining["蓝汐"]["id"] == created["蓝汐"]["id"]
        assert "阿绫" in remaining["乐正绫"]["aliases"]
        assert "天依" in remaining["洛天依"]["aliases"]
        assert confirmations
        assert "乐正绫" in confirmations[0]
        assert "洛天依" in confirmations[0]
        assert "蓝晞" not in confirmations[0]
        network = runtime.characters_network()
        assert len(network["nodes"]) == 4
        assert len(network["edges"]) == 1
        assert network["edges"][0]["source_name"] == "乐正绫"
        assert network["edges"][0]["target_name"] == "洛天依"
        assert len(page.nodes) == 4
        assert len(page.edges) == 1
        assert len(page.relation_tree.get_children()) == 1
        characters = app.pages["characters"]
        assert len(characters.tree.get_children()) == 4
        assert app.status.get() == app.t("relations.organizeMerged").format(groups=2, removed=2)
    finally:
        app.close()
        gc.collect()


def test_native_characters_organize_entry_and_notification(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from storyloom.native import characters as native_characters

    app = make_app(tmp_path, monkeypatch)
    try:
        root = app.root
        root.geometry("1200x800+20+20")
        runtime = app.runtime
        alias = runtime.characters.create({"name": "阿绫"})
        canonical = runtime.characters.create({"name": "乐正绫", "aliases": "阿绫"})
        page = app.pages["characters"]
        app.show_page("characters")
        root.update()
        calls: list[bool] = []

        def fake_organize(use_web: bool = True) -> dict:
            calls.append(use_web)
            return {
                "groups": [
                    {
                        "keep_id": canonical["id"],
                        "keep_name": "乐正绫",
                        "merge_ids": [alias["id"]],
                        "merge_names": ["阿绫"],
                        "reason": "昵称",
                    }
                ],
                "queries": [],
                "lookups": [],
                "characters": 2,
            }

        monkeypatch.setattr(runtime, "organize_characters", fake_organize)
        monkeypatch.setattr(page, "run_background", lambda work, done, **kwargs: done(work()))
        monkeypatch.setattr(native_characters.messagebox, "askyesno", lambda *args, **kwargs: True)
        page.allow_web.set(False)
        page.organize_characters()
        root.update()
        assert calls == [False]
        names = {character["name"] for character in runtime.characters.list()}
        assert names == {"乐正绫"}
        merged = runtime.characters.get(canonical["id"])
        assert "阿绫" in merged["aliases"]
        assert len(page.tree.get_children()) == 1
        assert len(app.pages["relations"].nodes) == 1
        assert app.status.get() == app.t("relations.organizeMerged").format(groups=1, removed=1)

        infos: list[tuple] = []
        monkeypatch.setattr(
            native_characters.messagebox,
            "showinfo",
            lambda *args, **kwargs: infos.append(args),
        )
        assert page.apply_organize({"groups": []}) == 0
        assert infos
        assert infos[0][1] == app.t("relations.organizeNone")
    finally:
        app.close()
        gc.collect()


def test_native_relations_buttons_visible_at_150_percent_dpi(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from storyloom.native.app import NativeApplication

    runtime = demo_native(tmp_path, monkeypatch)
    config = runtime.config
    runtime.close()
    app = None
    try:
        root = create_root(2.0)
        app = NativeApplication(config, root=root)
        root.geometry("1102x726+20+20")
        app.runtime.characters.create({"name": "甲"})
        app.runtime.characters.create({"name": "乙"})
        checks = (
            ("characters", ("organize_button", "extract_button", "web_check")),
            ("relations", ("extract_button", "organize_button", "add_button")),
        )
        for name, attributes in checks:
            app.show_page(name)
            root.update_idletasks()
            root.update()
            page = app.pages[name]
            for attribute in attributes:
                widget = getattr(page, attribute)
                assert widget.winfo_ismapped(), attribute
                assert widget.winfo_width() >= widget.winfo_reqwidth(), attribute
                assert widget.winfo_height() >= widget.winfo_reqheight(), attribute
                assert widget.winfo_rootx() >= root.winfo_rootx(), attribute
                assert widget.winfo_rooty() >= root.winfo_rooty(), attribute
                assert (
                    widget.winfo_rootx() + widget.winfo_width()
                    <= root.winfo_rootx() + root.winfo_width()
                ), attribute
                assert (
                    widget.winfo_rooty() + widget.winfo_height()
                    <= root.winfo_rooty() + root.winfo_height()
                ), attribute
        assert app.pages["characters"].organize_button.cget("text") == app.t("relations.organize")
        assert app.pages["relations"].extract_button.cget("text") == app.t("relations.extract")
    finally:
        if app is not None:
            app.close()
        gc.collect()
