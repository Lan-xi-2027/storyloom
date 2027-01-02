"""Theme engine, appearance state, and Appearance page tests."""

from __future__ import annotations

import gc
import json
import time
from contextlib import suppress
from pathlib import Path
from typing import Any

import pytest

from storyloom.native.i18n import translate
from storyloom.native.theme import (
    DEFAULTS,
    PRESETS,
    TOKEN_GROUPS,
    TOKENS,
    AppearanceState,
    ThemeManager,
    aurora_frame,
    derive_colors,
    flow_frame,
    gradient_image,
    hex_to_rgb,
    luminance,
    mix,
    normalize_color,
    rgb_to_hex,
    stars_frame,
)
from storyloom.native.widgets import COLORS


@pytest.fixture(autouse=True)
def _restore_global_palette():
    """Never leak a customised COLORS palette into other test modules."""
    yield
    COLORS.clear()
    COLORS.update(DEFAULTS)


@pytest.fixture
def tk_root():
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError as exc:  # pragma: no cover - headless CI
        pytest.skip(f"Tk is unavailable: {exc}")
    try:
        root.geometry("1100x760+20+20")
        yield root
    finally:
        with suppress(Exception):
            root.destroy()
        gc.collect()


class _FakeRuntime:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)


class _FakeApp:
    """Minimal app surface used by ThemeManager, BackdropCanvas and AppearancePage."""

    def __init__(self, root: Any, data_dir: Path, language: str = "zh-CN"):
        self.root = root
        self.runtime = _FakeRuntime(data_dir)
        self.language = language
        self.navigation = None
        self.theme: ThemeManager | None = None
        self.status_messages: list[str] = []
        self.errors: list[str] = []
        self.style_calls = 0

    def _configure_style(self) -> None:
        self.style_calls += 1

    def t(self, key: str) -> str:
        return translate(key, self.language)

    def set_status(self, text: str) -> None:
        self.status_messages.append(text)

    def show_error(self, message: str) -> None:
        self.errors.append(message)


# ---------------------------------------------------------------------------
# Palette, state, derivation
# ---------------------------------------------------------------------------


def test_defaults_match_widget_palette_and_token_groups():
    assert set(DEFAULTS) == set(COLORS)
    assert set(DEFAULTS) == set(TOKENS)
    assert len(TOKENS) == len(set(TOKENS)) == 42
    for token, value in DEFAULTS.items():
        assert normalize_color(value) == value.lower()
        assert value.lower() == COLORS[token].lower()
    grouped = [token for _group, tokens in TOKEN_GROUPS for token in tokens]
    assert sorted(grouped) == sorted(DEFAULTS)
    assert derive_colors(AppearanceState()) == DEFAULTS


def test_color_helpers():
    assert normalize_color("#ABC") == "#aabbcc"
    assert normalize_color("aabbcc") == "#aabbcc"
    assert normalize_color("  #A1B2C3 ") == "#a1b2c3"
    assert normalize_color("#abcd") is None
    assert normalize_color("not-a-color") is None
    assert normalize_color(123) is None
    assert hex_to_rgb("#102030") == (16, 32, 48)
    assert rgb_to_hex((16, 32, 48)) == "#102030"
    assert mix("#000000", "#ffffff", 0.5) == "#808080"
    assert mix("#123456", "#ffffff", 0.0) == "#123456"
    assert mix("#123456", "#ffffff", 1.0) == "#ffffff"
    assert luminance("#000000") == 0.0
    assert luminance("#ffffff") == pytest.approx(1.0)
    assert luminance("#ffffff") > luminance("#808080") > luminance("#000000")


def test_state_roundtrip_presets_and_custom_flag():
    for key in PRESETS:
        state = AppearanceState.from_preset(key)
        assert state.preset == key
        assert state.palette == {}
        assert state.is_custom() is False
        restored = AppearanceState.from_dict(state.to_dict())
        assert restored == state
        palette = derive_colors(state)
        assert set(palette) == set(DEFAULTS)
        assert all(normalize_color(value) == value.lower() for value in palette.values())

    state = AppearanceState.from_preset("cyber")
    state.palette["accent"] = "#123456"
    state.background["angle"] = 200
    state.glass["strength"] = 71
    state.animation["speed"] = 66
    assert state.is_custom() is True
    assert AppearanceState.from_dict(state.to_dict()) == state

    # Selecting another preset resets the override layer.
    state.preset = "forest"
    assert state.is_custom() is True
    fresh = AppearanceState.from_preset("forest")
    assert fresh.is_custom() is False

    derived = {
        json.dumps(derive_colors(AppearanceState.from_preset(k)), sort_keys=True) for k in PRESETS
    }
    assert len(derived) == len(PRESETS)
    assert "default" in PRESETS and len(PRESETS) >= 6


def test_state_tolerates_bad_and_missing_data():
    default = AppearanceState.from_preset("default")
    assert AppearanceState.from_dict(None) == default
    assert AppearanceState.from_dict("nope") == default
    assert AppearanceState.from_dict([]) == default
    assert AppearanceState.from_dict({}) == default

    data = {
        "preset": "no-such-preset",
        "palette": {"accent": "not-a-color", "unknown": "#ffffff", "ink": "#ABC", 5: "#000000"},
        "background": {
            "kind": "plasma",
            "colors": ["#123456", "zzz", "#abcdef", "#111111", "#222222"],
            "angle": 9999,
            "image": "../../etc/passwd",
            "style": "nope",
            "paused": "yes",
        },
        "glass": {"enabled": "yes", "strength": 500},
        "animation": {"enabled": False, "speed": -10, "pulse": 0},
    }
    state = AppearanceState.from_dict(data)
    assert state.preset == "default"
    assert state.palette == {"ink": "#aabbcc"}
    assert state.background["kind"] == "solid"
    assert state.background["colors"] == ["#123456", "#abcdef", "#111111"]
    assert state.background["angle"] == 360
    assert state.background["image"] == ""
    assert state.background["style"] == "aurora"
    assert state.background["paused"] is False
    assert state.glass["enabled"] is False
    assert state.glass["strength"] == 100
    assert state.animation["enabled"] is False
    assert state.animation["speed"] == 5
    assert state.animation["pulse"] is True

    # An image background with no usable file falls back to a solid background.
    orphan = AppearanceState.from_dict({"background": {"kind": "image", "image": ""}})
    assert orphan.background["kind"] == "solid"


def test_state_save_and_load_atomic(tmp_path):
    path = tmp_path / "nested" / "appearance.json"
    state = AppearanceState.from_preset("forest")
    state.palette["accent"] = "#112233"
    state.background["paused"] = True
    state.save(path)
    assert path.is_file()
    assert AppearanceState.load(path) == state
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["palette"] == {"accent": "#112233"}
    assert payload["version"] == 1
    leftovers = [item.name for item in path.parent.iterdir() if item.name != "appearance.json"]
    assert leftovers == []

    # Corrupt JSON and missing files both fall back to the default preset.
    path.write_text("{not json", encoding="utf-8")
    assert AppearanceState.load(path) == AppearanceState.from_preset("default")
    assert AppearanceState.load(tmp_path / "missing.json") == AppearanceState.from_preset("default")


def test_derive_colors_glass_strength_and_overrides():
    base = derive_colors(AppearanceState.from_preset("default"))
    assert base == DEFAULTS

    glass = AppearanceState.from_preset("default")
    glass.glass["enabled"] = True
    glass.glass["strength"] = 70
    palette = derive_colors(glass)
    assert palette == derive_colors(glass)
    assert palette["surface"] != base["surface"]
    assert palette["background"] != base["background"]
    assert palette["surface"] != palette["background"]
    assert palette["sidebar"] != base["sidebar"]
    assert palette["accent"] == base["accent"]
    assert palette["ink"] == base["ink"]
    assert set(palette) == set(DEFAULTS)

    def distance(first: str, second: str) -> int:
        return sum(abs(a - b) for a, b in zip(hex_to_rgb(first), hex_to_rgb(second), strict=True))

    # A vivid wallpaper makes the strength knob visible: stronger = more opaque
    # (closer to the preset's own surface), weaker = more tinted by the wallpaper.
    vivid = AppearanceState.from_preset("default")
    vivid.glass["enabled"] = True
    vivid.background.update({"kind": "solid", "colors": ["#ff7a18"]})
    vivid_weak = vivid.copy()
    vivid_weak.glass["strength"] = 5
    vivid_strong = vivid.copy()
    vivid_strong.glass["strength"] = 95
    weak_surface = derive_colors(vivid_weak)["surface"]
    strong_surface = derive_colors(vivid_strong)["surface"]
    assert hex_to_rgb(weak_surface)[2] < hex_to_rgb(strong_surface)[2] < 255
    assert distance(weak_surface, base["surface"]) > distance(strong_surface, base["surface"])
    for candidate in (weak_surface, strong_surface):
        assert hex_to_rgb(candidate)[0] > hex_to_rgb(candidate)[2]

    stronger = glass.copy()
    stronger.glass["strength"] = 100
    strong_palette = derive_colors(stronger)
    assert distance(strong_palette["surface"], base["surface"]) <= distance(
        palette["surface"], base["surface"]
    )

    # Explicit user colours beat every derived glass colour.
    glass.palette["surface"] = "#ff0000"
    glass.palette["background"] = "#00ff00"
    overridden = derive_colors(glass)
    assert overridden["surface"] == "#ff0000"
    assert overridden["background"] == "#00ff00"

    # Presets with glass keep their own base palette (dark themes stay dark).
    dark = derive_colors(AppearanceState.from_preset("starry"))
    assert luminance(dark["surface"]) < 0.5
    assert luminance(dark["ink"]) > luminance(dark["surface"])


def test_derive_colors_breathing_phase_is_deterministic():
    state = AppearanceState.from_preset("default")
    state.glass["enabled"] = True
    state.background.update({"kind": "solid", "colors": ["#ff7a18"]})
    first = derive_colors(state, phase=0.0)
    again = derive_colors(state, phase=0.0)
    other = derive_colors(state, phase=1.6)
    assert first == again
    assert first["surface"] != other["surface"]
    assert first["background"] != other["background"]
    assert first["accent"] == other["accent"] == DEFAULTS["accent"]
    assert first["ink"] == other["ink"] == DEFAULTS["ink"]
    assert first["on_accent"] == other["on_accent"] == DEFAULTS["on_accent"]


def test_derive_colors_samples_image_background(tmp_path):
    image_module = pytest.importorskip("PIL.Image")
    path = tmp_path / "wallpaper.png"
    image_module.new("RGB", (64, 64), (255, 0, 0)).save(path)

    state = AppearanceState.from_preset("default")
    state.glass["enabled"] = True
    state.glass["strength"] = 65
    state.background.update({"kind": "image", "image": "wallpaper.png"})
    palette = derive_colors(state, data_dir=tmp_path)
    red, _green, blue = hex_to_rgb(palette["surface"])
    assert red > blue + 20
    assert red > 200

    # A missing file is tolerated and falls back to the configured colours.
    fallback = derive_colors(state, data_dir=tmp_path / "nowhere")
    assert set(fallback) == set(DEFAULTS)
    assert all(normalize_color(value) for value in fallback.values())

    # A different sampled wallpaper leads to a different tint.
    green_path = tmp_path / "green.png"
    image_module.new("RGB", (64, 64), (0, 255, 0)).save(green_path)
    state.background["image"] = "green.png"
    green_palette = derive_colors(state, data_dir=tmp_path)
    assert green_palette["surface"] != palette["surface"]
    assert hex_to_rgb(green_palette["surface"])[1] > hex_to_rgb(green_palette["surface"])[0]


def test_background_rendering_functions_are_deterministic_and_animated():
    pytest.importorskip("PIL.Image")
    size = (160, 96)
    colors = ["#101a30", "#203a80", "#502070"]
    horizontal = gradient_image(size, colors, 0.0)
    vertical = gradient_image(size, colors, 90.0)
    assert horizontal is not None and vertical is not None
    assert horizontal.size == size
    assert horizontal.tobytes() != vertical.tobytes()
    solid = gradient_image(size, ["#123456"])
    assert solid is not None and solid.getpixel((0, 0)) == (0x12, 0x34, 0x56)
    assert solid.getpixel((159, 95)) == (0x12, 0x34, 0x56)
    assert gradient_image(size, []) is None

    for builder in (aurora_frame, flow_frame, stars_frame):
        first = builder(size, colors, 0.3)
        second = builder(size, colors, 1.9)
        repeat = builder(size, colors, 0.3)
        assert first is not None and second is not None and repeat is not None
        assert first.size == size
        assert first.tobytes() != second.tobytes(), builder.__name__
        assert first.tobytes() == repeat.tobytes(), builder.__name__


# ---------------------------------------------------------------------------
# ThemeManager without real widgets
# ---------------------------------------------------------------------------


def _manager(tmp_path: Path, *, with_root: Any = None) -> tuple[_FakeApp, ThemeManager]:
    app = _FakeApp(with_root, tmp_path / "data")
    manager = ThemeManager(app)
    app.theme = manager
    return app, manager


def test_manager_actions_persist_to_appearance_json(tmp_path):
    _app, manager = _manager(tmp_path)
    assert manager.path == tmp_path / "data" / "appearance.json"
    assert manager.palette == DEFAULTS

    assert manager.set_color("accent", "#FF0000") == "#ff0000"
    assert COLORS["accent"] == "#ff0000"
    assert manager.state.palette["accent"] == "#ff0000"
    manager.flush_save()
    payload = json.loads(manager.path.read_text(encoding="utf-8"))
    assert payload["palette"] == {"accent": "#ff0000"}

    manager.reset_color("accent")
    assert "accent" not in manager.state.palette
    assert COLORS["accent"] == DEFAULTS["accent"]
    manager.reset_color("accent")  # no-op

    manager.set_glass(enabled=True, strength=80)
    assert manager.state.glass == {"enabled": True, "strength": 80}
    assert manager.palette["surface"] != DEFAULTS["surface"]

    manager.set_background(kind="dynamic", style="stars", colors=["#101020", "#302060"], angle=90)
    assert manager.state.background["kind"] == "dynamic"
    assert manager.state.background["style"] == "stars"
    assert manager.state.background["colors"] == ["#101020", "#302060"]
    assert manager.state.background["angle"] == 90

    manager.set_animation(speed=77, enabled=False)
    assert manager.state.animation["speed"] == 77
    assert manager.state.animation["enabled"] is False

    manager.select_preset("forest")
    assert manager.state.preset == "forest"
    assert manager.state.palette == {}
    assert manager.palette == derive_colors(manager.state)
    assert manager.state.glass["enabled"] is True

    with pytest.raises(KeyError):
        manager.set_color("not-a-token", "#ffffff")
    with pytest.raises(ValueError):
        manager.set_color("accent", "nope")
    with pytest.raises(KeyError):
        manager.select_preset("not-a-preset")

    manager.reset()
    assert manager.state == AppearanceState.from_preset("default")
    assert manager.palette == DEFAULTS
    manager.flush_save()
    assert json.loads(manager.path.read_text(encoding="utf-8"))["preset"] == "default"


def test_manager_loads_corrupt_file_as_default_and_isolates_data_dirs(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "appearance.json").write_text("{broken", encoding="utf-8")
    _app, manager = _manager(tmp_path)
    assert manager.state == AppearanceState.from_preset("default")
    assert manager.palette == DEFAULTS

    manager.set_color("accent", "#00ff00")
    manager.flush_save()
    original = json.loads(manager.path.read_text(encoding="utf-8"))
    assert original["palette"]["accent"] == "#00ff00"

    other_dir = tmp_path / "other-data"
    manager.rebind(other_dir)
    assert manager.data_dir == other_dir
    assert manager.path == other_dir / "appearance.json"
    assert manager.state == AppearanceState.from_preset("default")
    assert COLORS["accent"] == DEFAULTS["accent"]

    manager.set_color("accent", "#0000ff")
    manager.flush_save()
    other = json.loads((other_dir / "appearance.json").read_text(encoding="utf-8"))
    assert other["palette"]["accent"] == "#0000ff"
    assert json.loads(manager.path.read_text(encoding="utf-8"))["palette"]["accent"] == "#0000ff"
    original_after = json.loads((data_dir / "appearance.json").read_text(encoding="utf-8"))
    assert original_after["palette"]["accent"] == "#00ff00"

    # Switching back loads the first data directory's theme again.
    manager.rebind(data_dir)
    assert manager.state.palette["accent"] == "#00ff00"
    assert COLORS["accent"] == "#00ff00"


def test_manager_background_image_import_copies_and_validates(tmp_path):
    image_module = pytest.importorskip("PIL.Image")
    _app, manager = _manager(tmp_path)
    source = tmp_path / "My Wallpaper.png"
    image_module.new("RGB", (40, 30), (10, 120, 220)).save(source)

    relative = manager.import_background_image(source)
    assert relative.startswith("images/appearance/")
    assert relative.endswith(".png")
    copied = tmp_path / "data" / relative
    assert copied.is_file()
    assert manager.state.background["kind"] == "image"
    assert manager.state.background["image"] == relative
    assert manager.resolve_image(relative) == copied

    # Replacing the image prunes the previous managed copy.
    second_source = tmp_path / "second.jpg"
    image_module.new("RGB", (40, 30), (220, 10, 10)).save(second_source)
    second = manager.import_background_image(second_source)
    assert second != relative
    assert not copied.exists()
    assert (tmp_path / "data" / second).is_file()

    manager.clear_background_image()
    assert manager.state.background["image"] == ""
    assert manager.state.background["kind"] == "gradient"
    assert len(manager.state.background["colors"]) >= 2
    assert not (tmp_path / "data" / second).exists()

    broken = tmp_path / "broken.png"
    broken.write_text("not an image", encoding="utf-8")
    with pytest.raises(ValueError):
        manager.import_background_image(broken)
    with pytest.raises(ValueError):
        manager.import_background_image(tmp_path / "missing.png")


# ---------------------------------------------------------------------------
# Real Tk widgets
# ---------------------------------------------------------------------------


def test_apply_restyles_real_widgets_and_canvas_items(tk_root, tmp_path):
    tk = pytest.importorskip("tkinter")
    from tkinter import ttk

    app, manager = _manager(tmp_path, with_root=tk_root)

    frame = tk.Frame(tk_root, background=COLORS["surface"])
    label = tk.Label(frame, text="hello", background=COLORS["surface"], foreground=COLORS["ink"])
    label.pack()
    frame.pack()
    entry = tk.Entry(
        tk_root,
        background=COLORS["surface_alt"],
        foreground=COLORS["ink"],
        insertbackground=COLORS["ink"],
        highlightbackground=COLORS["line"],
        highlightcolor=COLORS["accent"],
        selectbackground=COLORS["selection"],
        selectforeground=COLORS["selection_ink"],
    )
    entry.pack()
    text = tk.Text(
        tk_root,
        background=COLORS["surface"],
        foreground=COLORS["ink"],
        insertbackground=COLORS["ink"],
        highlightbackground=COLORS["line"],
        highlightcolor=COLORS["accent"],
        selectbackground=COLORS["selection"],
        selectforeground=COLORS["selection_ink"],
    )
    text.pack()
    text.tag_configure("custom", foreground="#123456")
    text.insert("1.0", "styled span", "custom")
    canvas = tk.Canvas(tk_root, background=COLORS["surface"], highlightthickness=0)
    canvas.pack()
    rect = canvas.create_rectangle(0, 0, 10, 10, fill=COLORS["background"], outline=COLORS["line"])

    app.navigation = tk.Frame(tk_root, background=COLORS["sidebar"])
    active = tk.Label(
        app.navigation,
        text="Active",
        background=COLORS["sidebar_active"],
        foreground=COLORS["sidebar_active_text"],
    )
    active.pack()
    title = tk.Label(
        app.navigation,
        text="StoryLoom",
        background=COLORS["sidebar"],
        foreground=COLORS["sidebar_title"],
    )
    title.pack()
    app.navigation.pack()
    ttk_button = ttk.Button(tk_root, text="themed", style="TButton")
    ttk_button.pack()
    tk_root.update_idletasks()

    manager.set_glass(enabled=True, strength=80)
    palette = manager.palette
    assert palette["surface"] != DEFAULTS["surface"]
    assert app.style_calls >= 1
    assert normalize_color(tk_root.cget("background")) == palette["background"]
    assert normalize_color(frame.cget("background")) == palette["surface"]
    assert normalize_color(label.cget("background")) == palette["surface"]
    assert normalize_color(label.cget("foreground")) == palette["ink"]
    assert normalize_color(entry.cget("background")) == palette["surface_alt"]
    assert normalize_color(entry.cget("foreground")) == palette["ink"]
    assert normalize_color(entry.cget("insertbackground")) == palette["ink"]
    assert normalize_color(entry.cget("highlightbackground")) == palette["line"]
    assert normalize_color(entry.cget("highlightcolor")) == palette["accent"]
    assert normalize_color(entry.cget("selectbackground")) == palette["selection"]
    assert normalize_color(entry.cget("selectforeground")) == palette["selection_ink"]
    assert normalize_color(text.cget("background")) == palette["surface"]
    assert normalize_color(text.cget("highlightbackground")) == palette["line"]
    assert normalize_color(text.cget("insertbackground")) == palette["ink"]
    assert normalize_color(canvas.cget("background")) == palette["surface"]
    assert normalize_color(canvas.itemcget(rect, "fill")) == palette["background"]
    assert normalize_color(canvas.itemcget(rect, "outline")) == palette["line"]

    # Rich-text tag colours are user content and must never be remapped.
    assert text.tag_cget("custom", "foreground") == "#123456"
    assert text.get("1.0", "end-1c") == "styled span"
    # ttk widgets are driven by the application stylesheet, not by the walker.
    assert ttk_button.winfo_class() == "TButton"

    # Sidebar fg tokens are disambiguated from the shared default white.
    manager.set_color("sidebar_active_text", "#ff0000")
    manager.set_color("sidebar_title", "#00ff00")
    assert normalize_color(active.cget("foreground")) == "#ff0000"
    assert normalize_color(title.cget("foreground")) == "#00ff00"
    assert normalize_color(label.cget("foreground")) == palette["ink"]

    # A second recolour maps from the *previous* palette, not from DEFAULTS.
    manager.set_color("surface", "#101010")
    assert normalize_color(frame.cget("background")) == "#101010"
    assert normalize_color(label.cget("background")) == "#101010"
    assert normalize_color(text.cget("background")) == "#101010"
    assert normalize_color(entry.cget("background")) == palette["surface_alt"]
    manager.set_color("accent", "#111111")
    accent_rect = canvas.create_rectangle
    accent_item = canvas.create_rectangle(0, 0, 5, 5, fill=COLORS["accent"], outline="")
    manager.set_color("accent", "#222222")
    assert normalize_color(canvas.itemcget(accent_item, "fill")) == "#222222"
    assert accent_rect is not None

    manager.stop()
    assert app.errors == []


def test_backdrop_animation_runs_pauses_and_stops(tk_root, tmp_path):
    pytest.importorskip("PIL.Image")
    app, manager = _manager(tmp_path, with_root=tk_root)
    manager.state = AppearanceState.from_preset("starry")
    manager.commit(restart=True, persist=False)
    backdrop = manager.attach(app)
    assert backdrop is not None
    tk_root.update_idletasks()
    # Force a deterministic size instead of waiting for the resize debounce.
    backdrop._size = (360, 220)
    backdrop.update_state(manager.state)
    backdrop._render()
    assert backdrop._item is not None
    assert backdrop.is_animating() is True
    assert backdrop._job is not None
    first_frames = backdrop._frames
    for _ in range(6):
        tk_root.update()
        time.sleep(0.05)
    assert backdrop._frames > first_frames
    assert backdrop._phase > 0.0
    assert manager.last_apply_ms >= 0.0

    # Two phases really produce different pixels.
    width, height = 160, 96
    colors = manager.state.background_colors()
    frame_a = backdrop._frame_image("dynamic", manager.state.background, colors, (width, height))
    saved_phase = backdrop._phase
    backdrop._phase = saved_phase + 1.9
    frame_b = backdrop._frame_image("dynamic", manager.state.background, colors, (width, height))
    backdrop._phase = saved_phase
    assert frame_a is not None and frame_b is not None
    assert frame_a.tobytes() != frame_b.tobytes()

    # Pausing stops scheduling; resuming starts again.
    manager.set_background(paused=True)
    assert backdrop._started is False
    assert backdrop._job is None
    jobs_before = backdrop._frames
    tk_root.update()
    time.sleep(0.08)
    tk_root.update()
    assert backdrop._frames == jobs_before
    manager.set_background(paused=False)
    assert backdrop._started is True
    assert backdrop._job is not None

    # Pulse recolours glass surfaces without touching accent/ink.
    surface_before = manager.palette["surface"]
    ink_before = manager.palette["ink"]
    manager.pulse(2.4)
    assert manager.palette["surface"] != surface_before
    assert manager.palette["ink"] == ink_before

    manager.stop()
    assert backdrop._started is False
    assert backdrop._job is None
    jobs_after_stop = backdrop._frames
    tk_root.update()
    time.sleep(0.08)
    tk_root.update()
    assert backdrop._frames == jobs_after_stop
    assert app.errors == []


def test_glass_toggle_changes_only_tinted_tokens(tk_root, tmp_path):
    pytest.importorskip("tkinter")
    _app, manager = _manager(tmp_path, with_root=tk_root)
    default = dict(manager.palette)
    manager.set_glass(enabled=True, strength=55)
    glassed = manager.palette
    changed = {token for token in DEFAULTS if default[token] != glassed[token]}
    assert {"surface", "background", "line", "sidebar"} <= changed
    assert {"accent", "ink", "on_accent", "danger"} & changed == set()
    manager.set_glass(enabled=False)
    assert manager.palette == default


# ---------------------------------------------------------------------------
# Appearance page
# ---------------------------------------------------------------------------


def test_appearance_page_builds_and_recolors_live(tk_root, tmp_path):
    pytest.importorskip("PIL.Image")
    from tkinter import ttk

    from storyloom.native.appearance import AppearancePage

    app, manager = _manager(tmp_path, with_root=tk_root)
    container = ttk.Frame(tk_root)
    container.pack(fill="both", expand=True)
    page = AppearancePage(container, app)
    page.pack(fill="both", expand=True)
    tk_root.update_idletasks()
    tk_root.update()

    assert set(page._rows) == set(DEFAULTS)
    assert page._rows["accent"]["entry"].get() == manager.palette["accent"]
    assert page._preset_buttons
    assert str(page._preset_buttons["default"].cget("style")) == "Accent.TButton"
    assert page._on_theme_changed in manager._listeners

    # Manager change refreshes swatch, entry and the reset button.
    manager.set_color("accent", "#ff0000")
    tk_root.update_idletasks()
    assert page._rows["accent"]["entry"].get() == "#ff0000"
    assert normalize_color(page._rows["accent"]["swatch"].cget("background")) == "#ff0000"
    assert page._rows["accent"]["reset"].instate(["disabled"]) is False
    assert page._rows["ink"]["reset"].instate(["disabled"]) is True

    # Invalid hex reverts and reports; valid hex applies normalised.
    entry = page._rows["accent"]["entry"]
    entry.delete(0, "end")
    entry.insert(0, "#zzz")
    page._apply_token_entry("accent")
    assert COLORS["accent"] == "#ff0000"
    assert entry.get() == "#ff0000"
    assert app.status_messages[-1] == app.t("appearance.colors.invalid")
    entry.delete(0, "end")
    entry.insert(0, "#0A0B0C")
    page._apply_token_entry("accent")
    assert COLORS["accent"] == "#0a0b0c"
    assert manager.state.palette["accent"] == "#0a0b0c"
    page._reset_token("accent")
    assert "accent" not in manager.state.palette
    assert COLORS["accent"] == DEFAULTS["accent"]

    # Glass toggle + preset buttons.
    page.glass_toggle.set(True)
    page._on_glass_toggle()
    assert manager.state.glass["enabled"] is True
    assert COLORS["surface"] != DEFAULTS["surface"]
    page._select_preset("forest")
    assert manager.state.preset == "forest"
    assert page.status_label.cget("text") == app.t("appearance.statusPreset").format(
        preset=app.t("appearance.preset.forest")
    )
    assert str(page._preset_buttons["forest"].cget("style")) == "Accent.TButton"
    tk_root.update_idletasks()
    assert page._rows["accent"]["entry"].get() == manager.palette["accent"]

    # Background kind switching updates the state and shows/hides the right frames.
    page.bg_kind.set("gradient")
    page._on_kind()
    assert manager.state.background["kind"] == "gradient"
    assert len(manager.state.background["colors"]) >= 2
    assert page.dynamic_frame.winfo_manager() == ""
    assert page.image_frame.winfo_manager() == ""
    page.bg_kind.set("dynamic")
    page._on_kind()
    assert manager.state.background["kind"] == "dynamic"
    assert page.dynamic_frame.winfo_manager() == "pack"
    page._on_style()
    assert manager.state.background["style"] == manager.state.background["style"]

    # Third colour checkbox appends/removes the third stop.
    page.bg_third.set(True)
    page._on_third()
    assert len(manager.state.background["colors"]) == 3
    page.bg_third.set(False)
    page._on_third()
    assert len(manager.state.background["colors"]) == 2

    # Pause/play button toggles the paused flag and the label.
    page._toggle_pause()
    assert manager.state.background["paused"] is True
    assert page.pause_button.cget("text") == app.t("appearance.bg.play")
    page._toggle_pause()
    assert manager.state.background["paused"] is False

    # Image kind shows the image row.
    page.bg_kind.set("image")
    page._on_kind()
    assert manager.state.background["kind"] == "image"
    assert page.image_frame.winfo_manager() == "pack"
    page._clear_image()
    assert manager.state.background["kind"] == "gradient"
    assert manager.state.background["image"] == ""

    # The preview canvas draws a real image.
    page._draw_preview()
    tk_root.update_idletasks()
    assert page._preview_photo is not None

    # Reset restores the default preset and marks it active.
    page._reset()
    assert manager.state == AppearanceState.from_preset("default")
    assert COLORS["accent"] == DEFAULTS["accent"]
    assert page.status_label.cget("text") == app.t("appearance.statusPreset").format(
        preset=app.t("appearance.preset.default")
    )

    page.close()
    assert page._on_theme_changed not in manager._listeners
    manager.stop()
    assert app.errors == []


# ---------------------------------------------------------------------------
# Full native application integration
# ---------------------------------------------------------------------------


def test_native_app_appearance_persists_and_applies_on_restart(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    pytest.importorskip("PIL.Image")
    from storyloom.desktop.config import desktop_config
    from storyloom.native.app import NativeApplication

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    config = desktop_config(demo=True)
    app = NativeApplication(config)
    try:
        app.root.withdraw()
        assert app.PAGE_CLASSES["appearance"] is not None
        assert "appearance" in app.nav_items
        assert app.nav_buttons["appearance"]["text"] == app.t("nav.appearance")
        app.show_page("appearance")
        page = app.pages["appearance"]

        app.theme.set_color("accent", "#123456")
        app.theme.set_glass(enabled=True, strength=72)
        app.theme.set_background(kind="gradient", colors=["#223344", "#99aabb"], angle=30)
        app.theme.flush_save()

        data_dir = Path(app.runtime.data_dir)
        payload = json.loads((data_dir / "appearance.json").read_text(encoding="utf-8"))
        assert payload["palette"]["accent"] == "#123456"
        assert payload["glass"] == {"enabled": True, "strength": 72}
        assert payload["background"]["kind"] == "gradient"
        assert payload["background"]["colors"] == ["#223344", "#99aabb"]
        assert payload["background"]["angle"] == 30
        assert COLORS["accent"] == "#123456"
        saved_surface = app.theme.palette["surface"]
        assert saved_surface != DEFAULTS["surface"]
        assert normalize_color(page._rows["accent"]["swatch"].cget("background")) == "#123456"
        app.close()
        app = None

        app2 = NativeApplication(config)
        try:
            app2.root.withdraw()
            assert app2.theme.state.palette["accent"] == "#123456"
            assert app2.theme.state.glass == {"enabled": True, "strength": 72}
            assert app2.theme.state.background["kind"] == "gradient"
            assert COLORS["accent"] == "#123456"
            assert app2.theme.palette["surface"] == saved_surface
            app2.show_page("articles")
            articles = app2.pages["articles"]
            assert articles.winfo_class()
            app2.show_page("appearance")
            assert app2.pages["appearance"]._rows["accent"]["entry"].get() == "#123456"
        finally:
            app2.close()
    finally:
        if app is not None:
            app.close()
        gc.collect()


def test_hidden_page_catches_up_after_background_pulse(tmp_path, monkeypatch):
    """Pages hidden during a dynamic pulse must not stay on the stale palette."""
    pytest.importorskip("tkinter")
    pytest.importorskip("PIL.Image")
    import tkinter as tk

    from storyloom.desktop.config import desktop_config
    from storyloom.native.app import NativeApplication

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    root = tk.Tk()
    root.withdraw()
    app = None
    try:
        app = NativeApplication(desktop_config(demo=True), root=root)
        app.show_page("appearance")
        page = app.pages["appearance"]
        manager = app.theme
        manager.select_preset("forest")
        root.update_idletasks()
        heading = page.winfo_children()[0]
        static_background = manager.palette["background"]
        assert normalize_color(heading.cget("background")) == static_background

        pulsed = derive_colors(manager.state, data_dir=manager.data_dir, phase=1.2)
        assert pulsed["background"] != static_background
        assert pulsed["surface"] != manager.palette["surface"]
        changed = {token for token, value in pulsed.items() if manager.palette.get(token) != value}
        app.show_page("articles")  # hides the appearance page
        root.update_idletasks()
        manager._apply_palette(pulsed, pulse=True, allowed=changed)
        assert manager.palette["background"] == pulsed["background"]
        # The hidden page kept the old palette during the pulse ...
        assert normalize_color(heading.cget("background")) == static_background

        # ... and catches up as soon as it is shown again.
        app.show_page("appearance")
        root.update_idletasks()
        assert normalize_color(heading.cget("background")) == pulsed["background"]
        assert normalize_color(page.form.cget("background")) == pulsed["background"]
        card = page.form.winfo_children()[0]
        assert normalize_color(card.surface.cget("background")) == pulsed["surface"]

        # A later full commit keeps following the remembered tokens.
        manager.set_color("accent", "#101010")
        assert normalize_color(page._rows["accent"]["swatch"].cget("background")) == "#101010"
        assert normalize_color(card.surface.cget("background")) == manager.palette["surface"]
    finally:
        if app is not None:
            app.close()
        else:
            with suppress(Exception):
                root.destroy()
        gc.collect()
