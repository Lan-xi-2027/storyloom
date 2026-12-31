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
        assert len(runtime.styles()) == 5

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
