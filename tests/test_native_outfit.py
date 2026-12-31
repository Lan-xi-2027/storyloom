"""Real-Tk tests for the native AI outfit-setting dialog."""

from __future__ import annotations

import gc
import time

import pytest

from storyloom.desktop.config import desktop_config


def pump_until(app, predicate, timeout: float = 12.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.root.update()
        if predicate():
            return True
        time.sleep(0.02)
    return False


def create_root():
    """Create a Tk root, retrying when the bundled Tcl runtime fails once."""
    import tkinter as tk

    last: Exception | None = None
    for _attempt in range(5):
        try:
            return tk.Tk()
        except tk.TclError as exc:
            last = exc
            time.sleep(0.05)
    raise last  # type: ignore[misc]


def make_app(tmp_path, monkeypatch, *, language: str = "en-US"):
    pytest.importorskip("tkinter")
    from storyloom.native.app import NativeApplication

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    config = desktop_config(demo=True)
    config.app.language = language
    app = NativeApplication(config, root=create_root())
    app.root.geometry("1080x700+30+30")
    app.root.update()
    app.show_page("characters")
    app.root.update()
    return app


def test_native_outfit_dialog_demo_flow_and_save(tmp_path, monkeypatch):
    from storyloom.native.widgets import get_text

    app = make_app(tmp_path, monkeypatch, language="zh-CN")
    try:
        page = app.pages["characters"]
        assert "outfit" in page.fields
        assert page.outfit_button.winfo_ismapped()
        character = app.runtime.characters.create(
            {"name": "Mara", "role": "Traveler", "outfit": ""}
        )
        page.load(character)
        page.refresh_list(select_id=character["id"])
        app.root.update()
        page.tabs.select(1)
        app.root.update()
        assert page.fields["outfit"].winfo_ismapped()

        dialog = page.open_outfit_dialog()
        assert dialog is not None
        app.root.update()
        assert dialog.window.title() == page.t("characters.outfitAi")
        assert "disabled" in dialog.web_check.state()
        assert not dialog.result_frame.winfo_ismapped()
        assert "disabled" in dialog.apply_button.state()

        dialog._start()
        assert pump_until(app, lambda: not dialog._busy, timeout=15.0)
        app.root.update()
        assert dialog._result is not None
        assert dialog._result["outfit"]
        assert "离线演示" in get_text(dialog.result_text)
        assert dialog.result_frame.winfo_ismapped()
        assert dialog.apply_button.state() == ()
        assert "disabled" in dialog.lookups_button.state()
        assert dialog.start_button.cget("text") == page.t("characters.outfitRegenerate")
        assert dialog.status_label.cget("text") == page.t("characters.outfitStatusDone")

        dialog._apply()
        app.root.update()
        assert not dialog._alive()
        expected = get_text(page.fields["outfit"]).strip()
        assert expected
        assert page.tabs.index(page.tabs.select()) == 1
        assert app.status.get() == page.t("characters.outfitApplied")
        # Applying fills the field and saves the profile in one step.
        saved = app.runtime.characters.get(character["id"])
        assert saved is not None and saved["outfit"] == expected
        app.root.update_idletasks()
        app.root.update()
        scroll = page.form_scrolls[1]
        holder = page.field_holders["outfit"]
        top = holder.winfo_rooty() - scroll.canvas.winfo_rooty()
        assert 0 <= top <= scroll.canvas.winfo_height(), "outfit field should be scrolled into view"

        page.save()
        saved = app.runtime.characters.get(character["id"])
        assert saved is not None and saved["outfit"] == expected
    finally:
        app.close()
        gc.collect()


def test_native_outfit_dialog_images_hint_stages_and_failure(tmp_path, monkeypatch):
    from storyloom.native import outfit as outfit_module
    from storyloom.native.widgets import get_text

    app = make_app(tmp_path, monkeypatch)
    try:
        page = app.pages["characters"]
        warnings: list[tuple[str, str]] = []
        errors: list[tuple[str, str]] = []
        monkeypatch.setattr(
            outfit_module.messagebox,
            "showwarning",
            lambda title, message, **kwargs: warnings.append((title, message)),
        )
        monkeypatch.setattr(
            "storyloom.native.app.messagebox.showerror",
            lambda title, message, **kwargs: errors.append((title, message)),
        )
        character = app.runtime.characters.create(
            {"name": "Mara", "role": "Traveler", "outfit": ""}
        )
        page.load(character)
        page.refresh_list(select_id=character["id"])
        app.root.update()

        page.clear_form()
        assert page.open_outfit_dialog() is None
        assert warnings and warnings[-1][1] == page.t("characters.outfitNeedName")

        page.load(character)
        app.root.update()
        dialog = page.open_outfit_dialog()
        assert dialog is not None
        app.root.update()

        image_dir = tmp_path / "images"
        image_dir.mkdir()
        paths = []
        for index in range(7):
            path = image_dir / f"ref{index}.png"
            path.write_bytes(b"png")
            paths.append(str(path))
        text_file = image_dir / "notes.txt"
        text_file.write_text("not an image", encoding="utf-8")
        monkeypatch.setattr(
            outfit_module.filedialog,
            "askopenfilenames",
            lambda **kwargs: (paths[0], paths[1], paths[0], str(text_file)),
        )
        dialog._add_images()
        app.root.update()
        assert dialog._images == [str(image_dir / "ref0.png"), str(image_dir / "ref1.png")]
        assert dialog.image_list.size() == 2
        assert dialog.count_label.cget("text") == page.t("characters.outfitCount").format(
            count=2, max=outfit_module.MAX_IMAGES
        )
        assert getattr(page, "_outfit_image_dir", None) == str(image_dir)

        monkeypatch.setattr(
            outfit_module.filedialog,
            "askopenfilenames",
            lambda **kwargs: tuple(paths[2:7]),
        )
        dialog._add_images()
        app.root.update()
        assert len(dialog._images) == outfit_module.MAX_IMAGES == 6
        assert warnings[-1][1] == page.t("characters.outfitTooMany").format(
            max=outfit_module.MAX_IMAGES, added=4
        )

        dialog.image_list.selection_set(0)
        dialog._remove_selected()
        assert len(dialog._images) == 5
        dialog._clear_images()
        assert dialog._images == []
        monkeypatch.setattr(
            outfit_module.filedialog,
            "askopenfilenames",
            lambda **kwargs: (paths[0],),
        )
        dialog._add_images()

        calls: dict = {}
        stages: list[str] = []

        def fake_generate(character_data, image_paths, *, use_web=True, hint="", progress=None):
            calls.update(
                character=dict(character_data),
                images=list(image_paths),
                use_web=use_web,
                hint=hint,
            )
            for stage in ("images", "queries", "search", "writing"):
                if progress is not None:
                    progress(stage)
                    stages.append(stage)
            return {
                "outfit": "Smoke outfit text",
                "queries": ["q1"],
                "lookups": [{"query": "q1", "snippets": ["snip"]}],
                "observed": "",
                "image_notes": "",
                "uncertainties": ["guess"],
                "images": 1,
            }

        app.runtime.generate_outfit = fake_generate
        dialog.hint_entry.insert(0, "x" * 600)
        dialog._start()
        assert pump_until(app, lambda: not dialog._busy, timeout=10.0)
        app.root.update()
        assert calls["images"] == [str(image_dir / "ref0.png")]
        assert len(calls["hint"]) == 500
        assert calls["character"]["name"] == "Mara"
        # Demo mode is offline: the checkbox is disabled and web lookups are skipped.
        assert "disabled" in dialog.web_check.state()
        assert calls["use_web"] is False
        assert stages == ["images", "queries", "search", "writing"]
        assert get_text(dialog.result_text) == "Smoke outfit text"
        assert "disabled" not in dialog.lookups_button.state()
        assert dialog.status_label.cget("text") == page.t("characters.outfitStatusDone")

        dialog._open_lookups()
        app.root.update()
        lookup_windows = [
            widget
            for widget in dialog.window.winfo_children()
            if widget.winfo_class() == "Toplevel"
        ]
        assert len(lookup_windows) == 1
        lookup_text = "\n".join(
            str(widget.get("1.0", "end-1c"))
            for widget in _walk(lookup_windows[0])
            if widget.winfo_class() == "Text"
        )
        assert "q1" in lookup_text and "snip" in lookup_text
        lookup_windows[0].destroy()
        app.root.update()
        assert app.root.grab_current() is dialog.window

        def fake_failure(character_data, image_paths, *, use_web=True, hint="", progress=None):
            raise RuntimeError("Smoke failure message")

        app.runtime.generate_outfit = fake_failure
        dialog._start()
        assert pump_until(app, lambda: not dialog._busy, timeout=10.0)
        app.root.update()
        assert errors and errors[-1][1] == "Smoke failure message"
        assert dialog.status_label.cget("text") == page.t("characters.outfitStatusFailed")
        assert "disabled" not in dialog.start_button.state()
        assert "disabled" not in dialog.close_button.state()

        dialog._close()
        app.root.update()
        assert not dialog._alive()
        assert app.root.grab_current() is None
    finally:
        app.close()
        gc.collect()


def test_native_outfit_overlong_text_warns_and_keeps_dialog(tmp_path, monkeypatch):
    from storyloom.native import outfit as outfit_module
    from storyloom.native.widgets import get_text

    app = make_app(tmp_path, monkeypatch, language="zh-CN")
    try:
        page = app.pages["characters"]
        warnings: list[tuple[str, str]] = []
        monkeypatch.setattr(
            outfit_module.messagebox,
            "showwarning",
            lambda title, message, **kwargs: warnings.append((title, message)),
        )
        character = app.runtime.characters.create({"name": "Mara", "outfit": "old outfit"})
        page.load(character)
        page.refresh_list(select_id=character["id"])
        app.root.update()
        dialog = page.open_outfit_dialog()
        assert dialog is not None
        app.root.update()
        dialog._show_result({"outfit": "x" * (outfit_module.OUTFIT_TEXT_LIMIT + 1)})
        dialog._refresh_controls()
        app.root.update()

        dialog._apply()
        app.root.update()
        assert dialog._alive(), "an overlong result must not close the dialog"
        assert warnings and warnings[-1][1] == page.t("characters.outfitTooLong").format(
            count=outfit_module.OUTFIT_TEXT_LIMIT + 1, max=outfit_module.OUTFIT_TEXT_LIMIT
        )
        assert get_text(page.fields["outfit"]).strip() == "old outfit"
        stored = app.runtime.characters.get(character["id"])
        assert stored is not None and stored["outfit"] == "old outfit"
        dialog._close()
        app.root.update()
    finally:
        app.close()
        gc.collect()


def test_native_outfit_apply_creates_new_character(tmp_path, monkeypatch):
    from storyloom.native.widgets import get_text

    app = make_app(tmp_path, monkeypatch, language="zh-CN")
    try:
        page = app.pages["characters"]
        page.clear_form()
        page.name.insert(0, "Nova")
        app.root.update()
        assert page.current is None
        assert page.apply_outfit("白色长袖衬衫配深蓝马甲。") is True
        app.root.update()
        assert page.current is not None
        records = [c for c in app.runtime.characters.list() if c["name"] == "Nova"]
        assert len(records) == 1
        assert records[0]["outfit"] == "白色长袖衬衫配深蓝马甲。"
        assert get_text(page.fields["outfit"]).strip() == "白色长袖衬衫配深蓝马甲。"
        assert app.status.get() == page.t("characters.outfitApplied")
    finally:
        app.close()
        gc.collect()


def _walk(widget):
    for child in widget.winfo_children():
        yield child
        yield from _walk(child)
