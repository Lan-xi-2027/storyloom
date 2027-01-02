"""Native Tk tests for the local image deployment page and its app wiring."""

from __future__ import annotations

import copy
import gc
import re
import time
from pathlib import Path
from typing import Any

import pytest

from storyloom.desktop.config import desktop_config
from storyloom.native import runtime as native_runtime

WINDOW_GEOMETRY = "1080x700+20+20"
SHORTCUT_KEYS = (
    "<Control-1>",
    "<Control-2>",
    "<Control-3>",
    "<Control-4>",
    "<Control-5>",
    "<Control-6>",
    "<Control-7>",
)
NAV_NAMES = (
    "articles",
    "writing",
    "agent",
    "lofter",
    "characters",
    "relations",
    "prompts",
    "styles",
    "images",
    "localgen",
    "appearance",
    "settings",
    "mobile",
)


def create_root(scaling: float) -> Any:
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
        root.tk.call("tk", "scaling", scaling)
        root.focus_force = lambda: None
        return root
    raise last  # type: ignore[misc]


def pump(root: Any, condition: Any, timeout: float = 8.0) -> bool:
    """Run the Tk event loop until ``condition`` holds or the timeout expires."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        root.update()
        if condition():
            return True
        time.sleep(0.02)
    root.update()
    return bool(condition())


def build_report(config: Any, *, installed: bool) -> dict[str, Any]:
    models = [
        {
            "id": "animagine",
            "name": "Animagine XL 4.0 Opt",
            "family": "SDXL",
            "summary": {"zh": "日系插画 SDXL 模型", "en": "Anime-focused SDXL model"},
            "license": "OpenRAIL++-M",
            "license_note": "check the model card for usage terms",
            "download_page": "https://huggingface.co/cagliostrolab/animagine-xl-4.0",
            "repo": "cagliostrolab/animagine-xl-4.0",
            "filename": "animagine-xl-4.0-opt.safetensors",
            "size_bytes": 6_938_350_040,
            "download_bytes": 6_938_350_040,
            "min_vram_gb": 6,
            "recommended_vram_gb": 8,
            "min_ram_gb": 16,
            "recommended_ram_gb": 24,
            "fit": "great",
            "recommended": True,
            "installed": installed,
        },
        {
            "id": "sdxl",
            "name": "SDXL Base 1.0",
            "family": "SDXL",
            "summary": "Stable Diffusion XL base model",
            "license": "OpenRAIL++-M",
            "download_page": "https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0",
            "repo": "stabilityai/stable-diffusion-xl-base-1.0",
            "filename": "sd_xl_base_1.0.safetensors",
            "size_bytes": 6_938_078_334,
            "download_bytes": 6_938_078_334,
            "min_vram_gb": 6,
            "recommended_vram_gb": 12,
            "min_ram_gb": 16,
            "recommended_ram_gb": 24,
            "fit": "runs",
            "recommended": False,
            "installed": False,
        },
        {
            "id": "flux-dev",
            "name": "FLUX.1 dev FP8",
            "family": "FLUX",
            "summary": "High quality FLUX dev model",
            "license": "FLUX.1 [dev] Non-Commercial License",
            "download_page": "https://huggingface.co/Comfy-Org/Flux-1-Dev",
            "repo": "Comfy-Org/Flux-1-Dev",
            "filename": "flux1-dev-fp8.safetensors",
            "size_bytes": 17_246_524_772,
            "download_bytes": 17_246_524_772,
            "min_vram_gb": 16,
            "recommended_vram_gb": 24,
            "min_ram_gb": 32,
            "recommended_ram_gb": 48,
            "fit": "unsupported",
            "recommended": False,
            "installed": False,
        },
    ]
    install = {
        "path": "G:/ComfyUI/ComfyUI_windows_portable/ComfyUI",
        "models_dir": "G:/ComfyUI/ComfyUI_windows_portable/ComfyUI/models",
        "checkpoints_dir": "G:/ComfyUI/ComfyUI_windows_portable/ComfyUI/models/checkpoints",
        "root": "G:/ComfyUI/ComfyUI_windows_portable",
        "launcher": "run_nvidia_gpu.bat",
        "python": "python_embeded/python.exe",
        "portable": True,
    }
    return {
        "hardware": {
            "platform": "Windows 11",
            "cpu": "Test CPU",
            "cpu_threads": 16,
            "ram_gb": 32.0,
            "gpu_name": "Test GPU",
            "vram_gb": 8.0,
            "gpu_count": 1,
            "has_gpu": True,
            "disk_free_gb": 254.1,
            "disk_total_gb": 1409.5,
            "models_dir": str(Path(config.data_dir) / "models"),
        },
        "installs": [install],
        "active_install": install,
        "running": {
            "ok": True,
            "base_url": "http://127.0.0.1:8188",
            "version": "0.50.0",
            "devices": [{"name": "Test GPU", "vram_total_gb": 8.0, "vram_free_gb": 7.0}],
            "ram_total_gb": 32.0,
            "checkpoints": ["animagine-xl-4.0-opt.safetensors"],
            "error": "",
        },
        "models_root": install["models_dir"],
        "configured": {
            "provider": "none",
            "base_url": "",
            "model": "",
            "workflow": "presets/workflows/sdxl_txt2img.json",
        },
        "models": models,
        "primary": copy.deepcopy(models[0]),
    }


class FakeLocalService:
    """Synchronous stand-in for LocalImageService, shared by the native page tests."""

    def __init__(self, config: Any, *, installed: bool) -> None:
        self.config = config
        self.report = build_report(config, installed=installed)
        self.recommendations_calls: list[dict[str, Any]] = []
        self.start_calls: list[dict[str, Any]] = []
        self.cancel_calls: list[str] = []
        self.setup_calls: list[dict[str, Any]] = []
        self.check_calls: list[bool] = []
        self.tasks: list[dict[str, Any]] = []
        self.test_result: dict[str, Any] = {
            "ok": True,
            "image_path": "",
            "seed": 20260101,
            "width": 512,
            "height": 512,
            "elapsed_seconds": 1.5,
            "prompt": "test",
            "error": "",
        }

    def recommendations(self, models_root: Any = None) -> dict[str, Any]:
        self.recommendations_calls.append({"models_root": models_root})
        return copy.deepcopy(self.report)

    def start_download(self, model_id: str, target_root: Any = None) -> dict[str, Any]:
        self.start_calls.append({"model_id": model_id, "target_root": target_root})
        model = next((item for item in self.report["models"] if item["id"] == model_id), {})
        task = {
            "model_id": model_id,
            "name": str(model.get("name") or model_id),
            "state": "running",
            "bytes": 1000,
            "total": 10_000,
            "percent": 10.0,
            "speed_bps": 250_000.0,
            "eta_seconds": 90.0,
            "file": f"{model_id}.safetensors.part",
            "mirror": "https://huggingface.co",
            "error": "",
            "started_at": 1.0,
            "updated_at": 2.0,
        }
        self.tasks.append(task)
        return dict(task)

    def cancel_download(self, model_id: str) -> dict[str, Any] | None:
        self.cancel_calls.append(model_id)
        task = next((item for item in self.tasks if item["model_id"] == model_id), None)
        if task is None:
            return None
        task["state"] = "cancelled"
        return dict(task)

    def downloads(self) -> list[dict[str, Any]]:
        return [dict(task) for task in self.tasks]

    def check(self, *, test: bool = False, model_id: Any = None) -> dict[str, Any]:
        self.check_calls.append(test)
        result: dict[str, Any] = {
            "ok": True,
            "steps": [
                {"id": "config", "label": "config", "ok": True, "detail": ""},
                {"id": "server", "label": "server", "ok": True, "detail": ""},
                {"id": "workflow", "label": "workflow", "ok": True, "detail": ""},
                {"id": "model", "label": "model", "ok": True, "detail": ""},
            ],
            "server": {"ok": True},
            "installed": True,
            "test": dict(self.test_result) if test else None,
        }
        return result

    def test_generation(self, prompt: Any = None, *, seed: int = 20260101) -> dict[str, Any]:
        return dict(self.test_result)

    def start_comfyui(self) -> dict[str, Any]:
        return {"ok": True, "started": True, "already_running": False, "detail": "started"}

    def setup(
        self,
        model_id: str | None = None,
        *,
        start_comfyui: bool = True,
        persist: bool = True,
        **kwargs: Any,
    ) -> dict[str, Any]:
        self.setup_calls.append(
            {"model_id": model_id, "start_comfyui": start_comfyui, "persist": persist}
        )
        model_id = model_id or "animagine"
        self.config.image = self.config.image.model_copy(
            update={
                "provider": "comfyui",
                "base_url": "http://127.0.0.1:8188",
                "model": "animagine-xl-4.0-opt.safetensors",
                "workflow": "presets/workflows/sdxl_txt2img.json",
                "auto_detect": True,
            }
        )
        return {
            "ok": True,
            "message": "connected",
            "model": {"id": model_id, "name": "Animagine XL 4.0 Opt"},
            "install": None,
            "base_url": "http://127.0.0.1:8188",
            "started": False,
            "server": {"ok": True},
            "persisted": persist,
            "config": {},
        }


def make_app(
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
    *,
    scaling: float = 1.33,
    geometry: str | None = None,
    installed: bool = True,
) -> tuple[Any, FakeLocalService]:
    from storyloom.native.app import NativeApplication

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    config = desktop_config(demo=True)
    fake = FakeLocalService(config, installed=installed)
    monkeypatch.setattr(native_runtime, "_LocalImageService", lambda _config: fake)
    root = create_root(scaling)
    app = NativeApplication(config, root=root)
    if geometry:
        root.geometry(geometry)
    return app, fake


def test_native_localgen_format_bytes_is_decimal():
    from storyloom.native.localimage import format_bytes

    assert format_bytes(0) == "0 B"
    assert format_bytes(999) == "999 B"
    assert format_bytes(1000) == "1.0 KB"
    assert format_bytes(6_938_350_040) == "6.9 GB"
    assert format_bytes(17_236_328_572) == "17.2 GB"
    assert format_bytes("bad") == "—"


def test_native_localgen_navigation_page_and_shortcuts(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from storyloom.native.app import NativeApplication
    from storyloom.native.localimage import LocalImagePage
    from storyloom.native.widgets import NAV_ITEMS

    names = [item[0] for item in NAV_ITEMS]
    assert names == list(NAV_NAMES)
    assert len(NAV_ITEMS) == 13
    entries = {item[0]: item for item in NAV_ITEMS}
    assert entries["localgen"] == ("localgen", "◫", "nav.localgen")
    assert names.index("localgen") == names.index("images") + 1
    assert NativeApplication.PAGE_CLASSES["localgen"] is LocalImagePage
    assert NativeApplication.NAV_GROUPS == (
        ("nav.group.workspace", ("articles", "writing", "agent", "lofter")),
        (
            "nav.group.studio",
            ("characters", "relations", "prompts", "styles", "images", "localgen"),
        ),
        ("nav.group.system", ("appearance", "settings", "mobile")),
    )
    domains = NativeApplication._AGENT_TOOL_DOMAINS
    assert domains["inspect_local_image_environment"] == "localgen"
    assert domains["download_local_image_model"] == "localgen"
    assert domains["setup_local_image_backend"] == "localgen"
    assert domains["test_local_image_generation"] == "images"

    app, _fake = make_app(tmp_path, monkeypatch)
    try:
        app.root.withdraw()
        for key in SHORTCUT_KEYS:
            assert app.root.bind(key), key
        app.show_page("localgen")
        page = app.pages["localgen"]
        assert isinstance(page, LocalImagePage)
        assert app.current_page == "localgen"
        assert app.nav_items["localgen"].active is True
        assert app.nav_buttons["localgen"]["text"] == app.t("nav.localgen")
        assert "localgen" in app.nav_items
    finally:
        app.close()
        gc.collect()


def test_native_localgen_page_fills_models_from_background_scan(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    app, fake = make_app(tmp_path, monkeypatch, geometry="1360x860+20+20")
    try:
        app.root.withdraw()
        app.show_page("localgen")
        page = app.pages["localgen"]
        assert pump(
            app.root,
            lambda: (
                len(page.model_tree.get_children()) == 3
                and page.refresh_button.instate(["!disabled"])
            ),
        )
        assert fake.recommendations_calls
        assert page.model_order == ["animagine", "sdxl", "flux-dev"]
        assert page.model_tree.get_children() == ("animagine", "sdxl", "flux-dev")
        assert page.selected == "animagine"
        assert page.banner_name.cget("text") == "Animagine XL 4.0 Opt"
        assert page.hw_values["gpu"].cget("text") == "Test GPU"
        assert page.hw_values["vram"].cget("text") == "8.0 GB"
        assert page.hw_values["ram"].cget("text") == "32.0 GB"
        assert "Test CPU" in page.hw_values["cpu"].cget("text")
        assert page.hw_values["disk"].cget("text")
        assert page.comfy_chip.cget("text") == page.t("localgen.chipRunning")
        assert page.comfy_status.cget("text")
        assert "G:/ComfyUI" in page.models_dir_label.cget("text")

        rows = {iid: page.model_tree.item(iid, "values") for iid in page.model_tree.get_children()}
        assert rows["animagine"][0] == "Animagine XL 4.0 Opt"
        assert rows["animagine"][1] == "6/8 GB"
        assert rows["animagine"][2] == "6.9 GB"
        assert rows["animagine"][3] == page.t("localgen.statusRecommendedInstalled")
        assert rows["sdxl"][3] == page.t("localgen.statusRuns")
        assert rows["flux-dev"][3] == page.t("localgen.statusNoVram")

        assert page.detail_name.cget("text") == "Animagine XL 4.0 Opt"
        assert "huggingface.co" in page.link_var.get()
        assert page.banner_button.cget("text") == page.t("localgen.connectInstalled")
        assert page._step_state["config"]["ok"] is None
        assert page.check_detail.cget("text") == page.t("localgen.checkNotRun")
    finally:
        app.close()
        gc.collect()


def test_native_localgen_download_button_starts_polls_and_cancels(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from storyloom.native.localimage import LocalImagePage

    monkeypatch.setattr(LocalImagePage, "POLL_MS", 15)
    app, fake = make_app(tmp_path, monkeypatch, installed=False, geometry="1360x860+20+20")
    try:
        app.root.withdraw()
        app.show_page("localgen")
        page = app.pages["localgen"]
        assert pump(app.root, lambda: len(page.model_tree.get_children()) == 3)
        assert page.banner_button.cget("text") == page.t("localgen.downloadThis")

        page.banner_action()
        assert pump(app.root, lambda: len(fake.start_calls) == 1)
        assert fake.start_calls[0] == {"model_id": "animagine", "target_root": None}
        assert pump(
            app.root,
            lambda: (
                bool(page._download_tasks)
                and page._download_tasks[0]["state"] == "running"
                and page._poll_job is not None
            ),
        )
        assert pump(
            app.root,
            lambda: float(page.download_progress.cget("value")) > 0,
        )
        assert "Animagine XL 4.0 Opt" in page.download_label.cget("text")
        info = page.download_info.cget("text")
        assert "10%" in info and "10.0 KB" in info
        assert page.cancel_button.instate(["!disabled"])

        fake.tasks[0].update(state="done", percent=100.0, bytes=10_000, speed_bps=0.0)
        assert pump(app.root, lambda: page._download_states.get("animagine") == "done")
        assert float(page.download_progress.cget("value")) == 100.0
        assert page.download_info.cget("text") == page.t("localgen.downloadInfoDone").format(
            total="10.0 KB"
        )
        assert page.cancel_button.instate(["disabled"])
        assert pump(app.root, lambda: len(fake.recommendations_calls) >= 2)

        page.start_download("sdxl")
        assert pump(app.root, lambda: len(fake.start_calls) == 2)
        assert pump(
            app.root,
            lambda: (
                any(
                    task["model_id"] == "sdxl" and task["state"] == "running"
                    for task in page._download_tasks
                )
                and page._poll_job is not None
            ),
        )
        page.cancel_download()
        assert pump(app.root, lambda: fake.cancel_calls == ["sdxl"])
        assert pump(app.root, lambda: page._download_states.get("sdxl") == "cancelled")
        assert fake.tasks[1]["state"] == "cancelled"
        assert page.download_info.cget("text") == page.t("localgen.downloadCancelled")
        assert page.cancel_button.instate(["disabled"])
    finally:
        app.close()
        gc.collect()


def test_native_localgen_connect_refreshes_settings_and_domains(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from PIL import Image

    app, fake = make_app(tmp_path, monkeypatch, installed=True, geometry="1360x860+20+20")
    try:
        app.root.withdraw()
        image_path = tmp_path / "localgen-test.png"
        Image.new("RGB", (64, 48), (90, 120, 200)).save(image_path)
        fake.test_result["image_path"] = str(image_path)

        app.show_page("settings")
        settings = app.pages["settings"]
        app.show_page("localgen")
        page = app.pages["localgen"]
        assert pump(app.root, lambda: page.selected == "animagine")
        assert page.banner_button.cget("text") == page.t("localgen.connectInstalled")

        page.banner_action()
        assert pump(app.root, lambda: len(fake.setup_calls) == 1)
        assert fake.setup_calls[0] == {
            "model_id": "animagine",
            "start_comfyui": True,
            "persist": False,
        }
        assert pump(app.root, lambda: fake.check_calls == [True])
        assert app.runtime.config.image.provider == "comfyui"

        assert pump(app.root, lambda: settings.image_provider.get() == "comfyui")
        assert settings.image_url.get() == "http://127.0.0.1:8188"
        assert settings.image_model.get() == "animagine-xl-4.0-opt.safetensors"
        assert settings.image_workflow.get() == "presets/workflows/sdxl_txt2img.json"
        assert settings.image_auto.get() is True

        assert pump(
            app.root,
            lambda: page.backend_label.cget("text") == "ComfyUI · animagine-xl-4.0-opt.safetensors",
        )
        assert pump(
            app.root,
            lambda: page.check_detail.cget("text") == page.t("localgen.checkAllPassed"),
        )
        assert page._step_state["config"]["ok"] is True
        assert page._step_state["test"]["ok"] is True
        assert pump(app.root, lambda: page.preview_image is not None)
        expected = page.t("localgen.testDone").format(width=512, height=512, seconds="1.5")
        assert page.preview_result.cget("text") == expected

        # A localgen domain refresh updates both the page (rescan) and the settings form.
        before = len(fake.recommendations_calls)
        app.runtime.config.image = app.runtime.config.image.model_copy(
            update={
                "provider": "a1111",
                "base_url": "http://127.0.0.1:7860",
                "model": "other-model.safetensors",
                "workflow": "presets/workflows/sdxl_txt2img.json",
                "auto_detect": False,
            }
        )
        app._refresh_domain("localgen")
        assert settings.image_provider.get() == "a1111"
        assert settings.image_url.get() == "http://127.0.0.1:7860"
        assert settings.image_model.get() == "other-model.safetensors"
        assert settings.image_auto.get() is False
        assert pump(app.root, lambda: len(fake.recommendations_calls) > before)

        # The settings domain alone also reloads the form from the live config.
        app.runtime.config.image = app.runtime.config.image.model_copy(
            update={
                "provider": "comfyui",
                "base_url": "http://127.0.0.1:8188",
                "model": "animagine-xl-4.0-opt.safetensors",
                "auto_detect": True,
            }
        )
        app._refresh_domain("settings")
        assert settings.image_provider.get() == "comfyui"
        assert settings.image_url.get() == "http://127.0.0.1:8188"
        assert settings.image_model.get() == "animagine-xl-4.0-opt.safetensors"
        assert settings.image_auto.get() is True

        # Reloading must never queue unsaved edits back into the runtime config.
        settings.image_model.delete(0, "end")
        settings.image_model.insert(0, "typed-but-not-saved.safetensors")
        app._refresh_domain("settings")
        assert settings.image_model.get() == "animagine-xl-4.0-opt.safetensors"
        assert app.runtime.config.image.model == "animagine-xl-4.0-opt.safetensors"
    finally:
        app.close()
        gc.collect()


@pytest.mark.parametrize(
    ("scaling", "geometry"),
    [
        (1.33, "1080x700+20+20"),
        (1.33, "1080x800+20+20"),
        (1.33, "1360x860+20+20"),
        (2.0, "1080x700+20+20"),
        (2.667, "1080x700+20+20"),
    ],
    ids=["min", "medium", "default", "scaling-2.0", "scaling-2.667"],
)
def test_native_navigation_ten_items_fit(tmp_path, monkeypatch, scaling, geometry):
    pytest.importorskip("tkinter")
    app, _fake = make_app(tmp_path, monkeypatch, scaling=scaling, geometry=geometry)
    try:
        root = app.root
        root.update_idletasks()
        root.update()
        assert len(app.nav_items) == 13
        assert app.nav_buttons["localgen"]["text"] == app.t("nav.localgen")
        assert app.nav_buttons["settings"]["text"] == app.t("nav.settings")
        footer = app.navigation.winfo_children()[-1]
        badge = footer.winfo_children()[-1]
        footer_top = footer.winfo_rooty() - root.winfo_rooty()
        badge_height = badge.winfo_height()
        assert footer_top > 0, (scaling, geometry)
        assert footer_top + footer.winfo_height() <= root.winfo_height() + 1
        assert badge_height > 12, (scaling, geometry, badge_height)
        for name, button in app.nav_items.items():
            assert button.winfo_ismapped(), name
            top = button.winfo_rooty() - root.winfo_rooty()
            bottom = top + button.winfo_height()
            assert top >= 0, name
            assert bottom <= footer_top, (scaling, geometry, name, bottom, footer_top)
        assert app._compact_navigation is (scaling >= 1.5)
    finally:
        app.close()
        gc.collect()


def test_native_localgen_i18n_covers_every_page_key():
    from storyloom.native.i18n import TEXT, translate

    source = (
        Path(__file__).resolve().parents[1] / "src" / "storyloom" / "native" / "localimage.py"
    ).read_text(encoding="utf-8")
    keys = set(re.findall(r"localgen\.[A-Za-z0-9_.]+", source))
    assert "localgen.step." in keys
    keys.discard("localgen.step.")
    for step in ("config", "server", "workflow", "model", "test"):
        keys.add(f"localgen.step.{step}")
    keys.add("nav.localgen")
    assert len(keys) >= 120
    missing = sorted(key for key in keys if key not in TEXT)
    assert missing == []
    for key in sorted(keys):
        english, chinese = TEXT[key]
        assert english and chinese, key
        assert english != key and chinese != key, key
        assert translate(key, "en-US") == english
        assert translate(key, "zh-CN") == chinese
        placeholders_en = sorted(re.findall(r"\{(\w+)\}", english))
        placeholders_zh = sorted(re.findall(r"\{(\w+)\}", chinese))
        assert placeholders_en == placeholders_zh, (key, placeholders_en, placeholders_zh)
    translated = {key for key in TEXT if key.startswith("localgen.")}
    assert translated == keys - {"nav.localgen"}


def test_native_localgen_page_handles_missing_service(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    app, _fake = make_app(tmp_path, monkeypatch)
    try:
        app.root.withdraw()
        page = app.pages["localgen"]
        app.runtime.localgen = None
        page.refresh()
        app.root.update_idletasks()
        assert page.comfy_status.cget("text") == page.t("localgen.unavailable")
        assert app.status.get() == page.t("localgen.unavailable")
        assert page._service() is None
        page.close()
    finally:
        app.close()
        gc.collect()


def test_native_runtime_tolerates_unavailable_localgen(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(native_runtime, "_LocalImageService", None)
    runtime = native_runtime.NativeRuntime(desktop_config(demo=True))
    try:
        assert runtime.localgen is None
    finally:
        runtime.close()

    def boom(_config: Any) -> Any:
        raise RuntimeError("localgen unavailable")

    monkeypatch.setattr(native_runtime, "_LocalImageService", boom)
    runtime = native_runtime.NativeRuntime(desktop_config(demo=True))
    try:
        assert runtime.localgen is None
    finally:
        runtime.close()


def test_native_runtime_exposes_real_localgen_service(tmp_path, monkeypatch):
    pytest.importorskip("storyloom.localgen")
    from storyloom.localgen import LocalImageService

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    runtime = native_runtime.NativeRuntime(desktop_config(demo=True))
    try:
        assert isinstance(runtime.localgen, LocalImageService)
    finally:
        runtime.close()
