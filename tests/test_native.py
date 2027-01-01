"""Native desktop services and real Tk widget smoke tests."""

from __future__ import annotations

import asyncio
import gc
import json

import pytest

from storyloom.desktop.config import desktop_config
from storyloom.native.runtime import NativeRuntime


def demo_native(tmp_path, monkeypatch) -> NativeRuntime:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    return NativeRuntime(desktop_config(demo=True))


def test_native_runtime_full_demo_without_http(tmp_path, monkeypatch):
    runtime = demo_native(tmp_path, monkeypatch)
    try:
        assert runtime.articles.list()[0]["title"] == "The Last Train to Bellweather"
        assert len(runtime.styles()) == 6

        async def writing() -> str:
            tokens = []
            async for token in runtime.write("continue", "The station waited.", ""):
                tokens.append(token)
            return "".join(tokens)

        assert "station lights" in asyncio.run(writing())
        run = runtime.generate_prompts(
            "A quiet station waits beneath the evening rain.",
            "soft-anime",
            3,
            1024,
            1024,
            False,
        )
        assert len(run["items"]) == 3
        item = run["items"][0]
        updated = runtime.update_prompt(item["id"], {"positive_en": "rainy platform"})
        assert "rainy platform" in updated["final_positive"]
        exported = runtime.export_prompts(run["id"], "json", True)
        assert len(json.loads(exported)) == 3
        result = runtime.generate_image(
            {
                "prompt_item_id": item["id"],
                "run_id": run["id"],
                "positive": updated["final_positive"],
                "negative": updated["negative_en"],
                "width": 1024,
                "height": 1024,
                "seed": -1,
            }
        )
        assert result["image_ids"]
        image = runtime.images.get(result["image_ids"][0])
        assert image["status"] == "completed"
        assert runtime.images.file_path(image["id"]).is_file()
        backup = runtime.export_backup()
        assert backup.startswith(b"PK")
        assert runtime.restore_backup(backup)["ok"]
        assert not (runtime.data_dir.parent / "data").exists()
    finally:
        runtime.close()
    assert not runtime._image_thread.is_alive()


def test_native_single_window_configuration_and_workflow(tmp_path, monkeypatch):
    """Exercise all native pages with one Tk interpreter, as in the packaged app."""
    pytest.importorskip("tkinter")
    from storyloom.native.app import NativeApplication
    from storyloom.native.widgets import get_text, set_text
    from storyloom.promptlab.styles import StyleTemplate, save_style

    runtime = demo_native(tmp_path, monkeypatch)
    config = runtime.config
    runtime.close()
    app = None
    try:
        app = NativeApplication(config)
        app.root.withdraw()
        for name in app.PAGE_CLASSES:
            app.show_page(name)
            app.root.update_idletasks()
        settings = app.pages["settings"]
        coordinates = {
            (widget.grid_info()["row"], widget.grid_info()["column"])
            for widget in settings.form.grid_slaves()
        }
        assert len(coordinates) == len(settings.form.grid_slaves())
        assert settings.candidate().data_dir == runtime.data_dir
        style = StyleTemplate(
            id="generic-test-style",
            name="Generic test style",
            name_en="Generic test style",
            description="A reusable fictional test preset",
            style="clean storybook illustration",
            positive="gentle light",
            negative="text, watermark",
        )
        save_style(app.runtime.data_dir, style)
        app.pages["styles"].refresh()
        app.pages["prompts"].refresh_styles()
        assert "generic-test-style" in app.pages["styles"].styles

        prompts = app.pages["prompts"]
        source = "A quiet station waits beneath the evening rain."
        run = app.runtime.generate_prompts(source, "soft-anime", 3, 1024, 1024, False)
        prompts.show_run(run)
        assert len(prompts.run["items"]) == 3
        set_text(prompts.positive, "edited station lights")
        assert prompts.save_item()
        assert "edited station lights" in get_text(prompts.final)
        prompts.scene.current(1)
        prompts.select_scene()
        assert prompts.item["scene_index"] == 2
        prompts.refresh_history(prompts.run["id"])
        assert prompts.history.selection()
        item = prompts.run["items"][0]
        app.runtime.generate_image(
            {
                "prompt_item_id": item["id"],
                "run_id": prompts.run["id"],
                "positive": item["final_positive"],
                "negative": item["negative_en"],
                "width": 1024,
                "height": 1024,
                "seed": -1,
            }
        )
        images = app.pages["images"]
        images.refresh()
        images.tree.selection_set(images.tree.get_children()[0])
        images.select()
        assert images.selected()["status"] == "completed"
        assert images.details["text"]

        settings.language.set("en-US")
        settings.save()
        assert app.language == "en-US"
        assert app.runtime.config.app.language == "en-US"
        assert app.nav_buttons["articles"]["text"] == "Article library"
        assert app.pages["settings"].candidate().data_dir == app.runtime.data_dir
        rendered = app.runtime.config.source_path.read_text(encoding="utf-8")
        assert "api_key_env" in rendered
        assert "demo-data" in rendered
        app.close()
        app.close()
    finally:
        if app is not None:
            app.close()
        gc.collect()


def test_native_character_extraction_editing_and_writing_context(tmp_path, monkeypatch):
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
        article = app.runtime.articles.list()[0]
        characters = app.pages["characters"]
        app.show_page("characters")
        items = app.runtime.extract_characters(
            app.runtime.articles.get(article["id"])["content"], article["id"]
        )
        assert [item["name"] for item in items] == ["Mara", "The Porter"]
        batch = app.runtime.extract_characters_batch([article["id"]])
        assert batch["articles_total"] == 1
        assert batch["articles_failed"] == 0
        assert {item["name"] for item in batch["items"]} == {"Mara", "The Porter"}
        characters.refresh_list(items[0]["id"])
        characters.tree.selection_set(str(items[0]["id"]))
        characters.select_character()
        assert characters.name.get() == "Mara"
        characters.role.delete(0, "end")
        characters.role.insert(0, "Traveler")
        characters.age.insert(0, "22")
        characters.gender.insert(0, "女")
        characters.fields["catchphrases"].insert("1.0", "……")
        characters.save()
        saved = app.runtime.characters.get(items[0]["id"])
        assert saved["role"] == "Traveler"
        assert saved["age"] == "22"
        assert saved["gender"] == "女"
        assert saved["catchphrases"] == "……"

        writing = app.pages["writing"]
        app.show_page("writing")
        assert {character["name"] for character in writing.characters} == {"Mara", "The Porter"}
        writing.instruction.insert("1.0", "@Mara 继续写下一段")
        selected = writing.selected_characters(get_text(writing.instruction))
        assert [character["name"] for character in selected] == ["Mara"]

        async def collect() -> str:
            tokens = []
            async for token in app.runtime.write(
                "continue",
                "The station waited.",
                get_text(writing.instruction),
                characters=selected,
            ):
                tokens.append(token)
            return "".join(tokens)

        assert "station lights" in asyncio.run(collect())

        characters.search.delete(0, "end")
        characters.search.insert(0, "Traveler")
        characters.refresh_list()
        assert len(characters.tree.get_children()) == 1
        monkeypatch.setattr(
            "storyloom.native.characters.messagebox.askyesno", lambda *args, **kwargs: True
        )
        characters.delete()
        assert app.runtime.characters.count() == 1
    finally:
        if app is not None:
            app.close()
        gc.collect()


def test_native_batch_picker_buttons_visible_and_selection(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    import tkinter as tk

    from storyloom.native.app import NativeApplication, create_tk_root

    runtime = demo_native(tmp_path, monkeypatch)
    config = runtime.config
    runtime.close()
    root = create_tk_root()
    root.tk.call("tk", "scaling", 2.0)
    app = None
    try:
        app = NativeApplication(config, root=root)
        for index in range(8):
            app.runtime.articles.create(f"Picker article {index + 1}", "content")
        app.show_page("characters")
        root.update_idletasks()
        root.update()
        page = app.pages["characters"]
        results: dict[str, object] = {}

        def descendants(widget, cls):
            found = []
            for child in widget.winfo_children():
                if child.winfo_class() == cls:
                    found.append(child)
                found.extend(descendants(child, cls))
            return found

        def find_dialog(widget):
            for child in widget.winfo_children():
                if isinstance(child, tk.Toplevel):
                    return child
                found = find_dialog(child)
                if found:
                    return found
            return None

        def probe():
            dialog = find_dialog(root)
            try:
                dialog.update_idletasks()
                width, height = dialog.winfo_width(), dialog.winfo_height()
                buttons = descendants(dialog, "TButton")
                results["mapped"] = [bool(button.winfo_ismapped()) for button in buttons]
                results["inside"] = [
                    button.winfo_rootx() - dialog.winfo_rootx() >= 0
                    and button.winfo_rootx() - dialog.winfo_rootx() + button.winfo_width() <= width
                    and button.winfo_rooty() - dialog.winfo_rooty() >= 0
                    and button.winfo_rooty() - dialog.winfo_rooty() + button.winfo_height()
                    <= height
                    for button in buttons
                ]
                tree = descendants(dialog, "Treeview")[0]
                rows = tree.get_children()
                results["rows"] = len(rows)
                by_text = {button.cget("text"): button for button in buttons}
                by_text[page.t("characters.selectAll")].invoke()
                dialog.update()
                results["after_all"] = len(tree.selection())
                by_text[page.t("characters.clearSelection")].invoke()
                dialog.update()
                results["after_clear"] = len(tree.selection())
                boxes = [tree.bbox(row) for row in rows]
                x = boxes[0][0] + 20
                tree.event_generate("<ButtonPress-1>", x=x, y=boxes[0][1] + 5)
                dialog.update()
                tree.event_generate("<B1-Motion>", x=x, y=boxes[3][1] + 5)
                dialog.update()
                tree.event_generate("<ButtonRelease-1>", x=x, y=boxes[3][1] + 5)
                dialog.update()
                results["after_drag"] = len(tree.selection())
                tree.selection_remove(*tree.selection())
                dialog.update()
                tree.event_generate("<Control-a>")
                dialog.update()
                results["after_ctrl_a"] = len(tree.selection())
            finally:
                dialog.destroy()

        root.after(250, probe)
        page.choose_articles()
        assert all(results["mapped"])
        assert all(results["inside"])
        assert results["rows"] == 9
        assert results["after_all"] == 9
        assert results["after_clear"] == 0
        assert results["after_drag"] == 4
        assert results["after_ctrl_a"] == 9
    finally:
        if app is not None:
            app.close()
        gc.collect()


def test_native_settings_presets_models_and_stored_key(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from storyloom.native.app import NativeApplication

    runtime = demo_native(tmp_path, monkeypatch)
    config = runtime.config
    runtime.close()
    app = None
    try:
        app = NativeApplication(config)
        app.root.withdraw()
        settings = app.pages["settings"]
        ollama_display = next(
            display
            for display, entry in settings._preset_entries.items()
            if entry["key"] == "ollama"
        )
        settings.preset.set(ollama_display)
        settings._preset_selected()
        assert settings.provider.get() == "openai_compatible"
        assert settings.base_url.get() == "http://127.0.0.1:11434"
        assert settings.chat_path.get() == "/v1/chat/completions"
        assert app.runtime.fetch_models() == ["local-demo"]

        app.runtime.store_api_key("sk-test-local-only")
        assert app.runtime.has_stored_key()
        stored_text = app.runtime.secrets.path.read_text(encoding="utf-8")
        assert "sk-test-local-only" not in stored_text
        app.runtime.clear_api_key()
        assert not app.runtime.has_stored_key()

        settings.model.set("llama3.2")
        settings.language.set("en-US")
        settings.api_key.delete(0, "end")
        settings.api_key.insert(0, "sk-test-saved-key")
        settings.save()
        assert app.runtime.has_stored_key()
        assert app.language == "en-US"
        assert app.runtime.config.llm.preset == "ollama"
        assert app.runtime.config.llm.base_url == "http://127.0.0.1:11434"
        rendered = app.runtime.config.source_path.read_text(encoding="utf-8")
        assert "sk-test-saved-key" not in rendered
        assert "sk-test-saved-key" not in app.runtime.secrets.path.read_text(encoding="utf-8")
        app.runtime.clear_api_key()
    finally:
        if app is not None:
            app.close()
        gc.collect()


def test_native_batch_article_import_feedback_and_limits(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from storyloom.native import articles as native_articles
    from storyloom.native.app import NativeApplication

    runtime = demo_native(tmp_path, monkeypatch)
    config = runtime.config
    runtime.close()
    app = None
    try:
        app = NativeApplication(config)
        app.root.withdraw()
        samples = tmp_path / "samples"
        samples.mkdir()
        (samples / "alpha.md").write_text("# Alpha\n\nFirst story.", encoding="utf-8")
        (samples / "beta.txt").write_text("Beta story body.", encoding="utf-8")
        (samples / "legacy.doc").write_text("Legacy word file.", encoding="utf-8")
        (samples / "big.txt").write_text("x" * (1024 * 1024 + 1), encoding="utf-8")
        monkeypatch.setattr(native_articles, "MAX_IMPORT_BYTES", 1024 * 1024)
        selected = tuple(
            str(samples / name) for name in ("alpha.md", "legacy.doc", "big.txt", "beta.txt")
        )
        monkeypatch.setattr(
            native_articles.filedialog, "askopenfilenames", lambda **kwargs: selected
        )
        warnings: list[tuple[str, str]] = []
        infos: list[tuple[str, str]] = []
        errors: list[str] = []
        monkeypatch.setattr(
            native_articles.messagebox,
            "showwarning",
            lambda title, message, **kwargs: warnings.append((title, message)),
        )
        monkeypatch.setattr(
            native_articles.messagebox,
            "showinfo",
            lambda title, message, **kwargs: infos.append((title, message)),
        )
        monkeypatch.setattr(app, "show_error", lambda message: errors.append(message))
        page = app.pages["articles"]
        app.show_page("articles")
        before = len(app.runtime.articles.list())
        page.import_articles()
        assert not errors
        assert len(app.runtime.articles.list()) == before + 2
        assert page.current is not None
        assert page.current["title"] == "Alpha"
        assert len(warnings) == 1 and not infos
        title, message = warnings[0]
        assert title == app.t("library.importMany")
        prefix = app.t("library.importPartial").format(imported=2, failed=2, details="")
        assert message.startswith(prefix)
        assert "legacy.doc:" in message
        assert "big.txt:" in message

        monkeypatch.setattr(native_articles, "MAX_IMPORT_FILES", 1)
        page.import_articles()
        assert errors == [app.t("library.importTooMany").format(limit=1)]
        assert len(app.runtime.articles.list()) == before + 2

        monkeypatch.setattr(native_articles, "MAX_IMPORT_BYTES", 10 * 1024 * 1024)
        monkeypatch.setattr(native_articles, "MAX_IMPORT_FILES", 50)
        monkeypatch.setattr(
            native_articles.filedialog,
            "askopenfilenames",
            lambda **kwargs: (str(samples / "alpha.md"),),
        )
        page.import_articles()
        assert len(infos) == 1
        assert infos[0][1] == app.t("library.importDone").format(count=1)
    finally:
        if app is not None:
            app.close()
        gc.collect()


def test_native_batch_import_button_stays_visible_at_150_percent_dpi(tmp_path, monkeypatch):
    """The article library actions must fit the narrow sidebar at high DPI."""
    pytest.importorskip("tkinter")

    from storyloom.native.app import NativeApplication, create_tk_root

    runtime = demo_native(tmp_path, monkeypatch)
    config = runtime.config
    runtime.close()
    app = None
    try:
        root = create_tk_root()
        root.tk.call("tk", "scaling", 192 / 72)
        root.focus_force = lambda: None
        app = NativeApplication(config, root=root)
        app.root.geometry("1102x726+20+20")
        app.show_page("articles")
        app.root.update_idletasks()
        app.root.update()
        page = app.pages["articles"]
        button = page.import_many_button
        assert button.cget("text") == app.t("library.importMany")
        assert button.winfo_ismapped()
        assert button.winfo_width() >= button.winfo_reqwidth()
        assert button.winfo_height() >= button.winfo_reqheight()
        assert (
            button.winfo_rootx() + button.winfo_width() <= root.winfo_rootx() + root.winfo_width()
        )
        assert (
            button.winfo_rooty() + button.winfo_height() <= root.winfo_rooty() + root.winfo_height()
        )
        assert page.tree.winfo_ismapped()
    finally:
        if app is not None:
            app.close()
        gc.collect()
