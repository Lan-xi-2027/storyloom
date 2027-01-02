"""Theme engine for StoryLoom's native Tk interface.

The engine keeps the module-level :data:`storyloom.native.widgets.COLORS`
palette in sync with a user-editable appearance state, derives the frosted
"glass" palette from the selected background, and restyles every plain Tk
widget that was built from the previous palette.  ttk widgets follow through
``NativeApplication._configure_style``.

Tk has no per-widget alpha channel, so the frosted-glass look is approximated:
the real wallpaper is painted on a full-window :class:`BackdropCanvas` below
the shell, the shell leaves a visible margin around its glass panels, and the
panel colours themselves are opaque blends of the background tint and the
preset surface colour.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import random
import re
import shutil
import time
import tkinter as tk
import zlib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from tkinter import ttk
from typing import Any

from .widgets import COLORS

try:  # Pillow ships with the desktop extra; the native app degrades to solid colours.
    from PIL import Image, ImageDraw, ImageEnhance, ImageOps, ImageTk
except Exception:  # pragma: no cover - exercised only without the desktop extra
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    ImageEnhance = None  # type: ignore[assignment]
    ImageOps = None  # type: ignore[assignment]
    ImageTk = None  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Palette tokens
# ---------------------------------------------------------------------------

DEFAULTS: dict[str, str] = {
    # surfaces
    "background": "#f3f4fb",
    "surface": "#ffffff",
    "surface_alt": "#f8f9fe",
    "surface_soft": "#eef1fb",
    "card_shadow": "#dde2f1",
    "line": "#e5e8f4",
    "line_strong": "#cbd1e4",
    # sidebar
    "sidebar": "#13142e",
    "sidebar_hover": "#1f2148",
    "sidebar_active": "#2d3175",
    "sidebar_active_text": "#ffffff",
    "sidebar_title": "#ffffff",
    "sidebar_text": "#dcdff4",
    "sidebar_muted": "#8f95bd",
    "sidebar_line": "#282c55",
    "sidebar_online": "#5eead4",
    # text
    "ink": "#181b35",
    "muted": "#5c6382",
    "subtle": "#959cb9",
    "on_accent": "#ffffff",
    "on_accent_disabled": "#f4f4ff",
    # accent
    "accent": "#5a58d6",
    "accent_hover": "#4a48c6",
    "accent_pressed": "#3e3cb4",
    "accent_soft": "#efeeff",
    "accent_ink": "#3a37b8",
    "accent_disabled": "#b9b8ef",
    "accent_2": "#0ea5a4",
    "accent_2_soft": "#e2f7f6",
    # highlight
    "gold": "#e4a578",
    "gold_soft": "#fdf1e7",
    "selection": "#e4e1ff",
    "selection_ink": "#2c2a95",
    # status
    "danger": "#d24747",
    "danger_hover": "#b93a3a",
    "danger_soft": "#fdeeee",
    "danger_line": "#f1cccc",
    "danger_line_active": "#e5b3b3",
    "success": "#16824a",
    "success_soft": "#e8f7ef",
    "warning": "#b45309",
    "warning_soft": "#fef3e2",
}

#: ``(group id, tokens)`` - the order is the order shown in the Appearance page.
TOKEN_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "canvas",
        (
            "background",
            "surface",
            "surface_alt",
            "surface_soft",
            "card_shadow",
            "line",
            "line_strong",
        ),
    ),
    (
        "sidebar",
        (
            "sidebar",
            "sidebar_hover",
            "sidebar_active",
            "sidebar_active_text",
            "sidebar_title",
            "sidebar_text",
            "sidebar_muted",
            "sidebar_line",
            "sidebar_online",
        ),
    ),
    ("text", ("ink", "muted", "subtle", "on_accent", "on_accent_disabled")),
    (
        "accent",
        (
            "accent",
            "accent_hover",
            "accent_pressed",
            "accent_soft",
            "accent_ink",
            "accent_disabled",
            "accent_2",
            "accent_2_soft",
        ),
    ),
    ("highlight", ("gold", "gold_soft", "selection", "selection_ink")),
    (
        "status",
        (
            "danger",
            "danger_hover",
            "danger_soft",
            "danger_line",
            "danger_line_active",
            "success",
            "success_soft",
            "warning",
            "warning_soft",
        ),
    ),
)

TOKENS: tuple[str, ...] = tuple(token for _group, tokens in TOKEN_GROUPS for token in tokens)

BACKGROUND_KINDS: tuple[str, ...] = ("solid", "gradient", "image", "dynamic")
DYNAMIC_STYLES: tuple[str, ...] = ("aurora", "flow", "stars")
IMAGE_EXTENSIONS: tuple[str, ...] = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
MAX_IMAGE_BYTES = 48 * 1024 * 1024
DEFAULT_PRESET = "default"

DEFAULT_BACKGROUND: dict[str, Any] = {
    "kind": "solid",
    "colors": ["#f3f4fb"],
    "angle": 135,
    "image": "",
    "style": "aurora",
    "paused": False,
}
DEFAULT_GLASS: dict[str, Any] = {"enabled": False, "strength": 55}
DEFAULT_ANIMATION: dict[str, Any] = {"enabled": True, "speed": 40, "pulse": True}

#: Built-in presets.  ``palette`` is merged over :data:`DEFAULTS`; the other
#: blocks replace the matching state blocks when the preset is selected.
PRESETS: dict[str, dict[str, Any]] = {
    "default": {
        "label_key": "appearance.preset.default",
        "palette": {},
        "background": {"kind": "solid", "colors": ["#f3f4fb"], "angle": 135, "style": "aurora"},
        "glass": {"enabled": False, "strength": 55},
        "animation": {"enabled": True, "speed": 40, "pulse": True},
    },
    "warm": {
        "label_key": "appearance.preset.warm",
        "palette": {
            "background": "#1a1512",
            "surface": "#241d19",
            "surface_alt": "#2c231e",
            "surface_soft": "#33271f",
            "card_shadow": "#120e0b",
            "line": "#3b2e25",
            "line_strong": "#5a4637",
            "sidebar": "#181310",
            "sidebar_hover": "#2a201a",
            "sidebar_active": "#4a3427",
            "sidebar_active_text": "#fff4e6",
            "sidebar_title": "#fff7ee",
            "sidebar_text": "#f2e3d3",
            "sidebar_muted": "#b09a88",
            "sidebar_line": "#3b2c22",
            "sidebar_online": "#fbbf24",
            "ink": "#f6eadc",
            "muted": "#c7b3a0",
            "subtle": "#99846f",
            "on_accent": "#ffffff",
            "on_accent_disabled": "#fff3e8",
            "accent": "#e8894a",
            "accent_hover": "#f09a5f",
            "accent_pressed": "#d4763a",
            "accent_soft": "#3a2a20",
            "accent_ink": "#ffc79b",
            "accent_disabled": "#6b503f",
            "accent_2": "#f2b35e",
            "accent_2_soft": "#3a2f1f",
            "gold": "#f4c07a",
            "gold_soft": "#3a2d1d",
            "selection": "#5a3a26",
            "selection_ink": "#ffe9d2",
            "danger": "#f87171",
            "danger_hover": "#ef5c5c",
            "danger_soft": "#3b2222",
            "danger_line": "#5c3330",
            "danger_line_active": "#7a403c",
            "success": "#6ee7a8",
            "success_soft": "#1f3328",
            "warning": "#fbbf24",
            "warning_soft": "#3b2f1a",
        },
        "background": {
            "kind": "gradient",
            "colors": ["#3a2418", "#131c26", "#5a3a26"],
            "angle": 140,
            "style": "aurora",
        },
        "glass": {"enabled": True, "strength": 50},
        "animation": {"enabled": True, "speed": 35, "pulse": True},
    },
    "minimal": {
        "label_key": "appearance.preset.minimal",
        "palette": {
            "background": "#f4f4f5",
            "surface": "#ffffff",
            "surface_alt": "#f7f7f8",
            "surface_soft": "#f1f1f3",
            "card_shadow": "#f0f0f2",
            "line": "#e5e7eb",
            "line_strong": "#d1d5db",
            "sidebar": "#fafafa",
            "sidebar_hover": "#f0f0f2",
            "sidebar_active": "#ebebee",
            "sidebar_active_text": "#111418",
            "sidebar_title": "#111418",
            "sidebar_text": "#1f2328",
            "sidebar_muted": "#6b7280",
            "sidebar_line": "#e5e7eb",
            "sidebar_online": "#10b981",
            "ink": "#111827",
            "muted": "#6b7280",
            "subtle": "#9ca3af",
            "on_accent": "#ffffff",
            "on_accent_disabled": "#f9fafb",
            "accent": "#111827",
            "accent_hover": "#1f2937",
            "accent_pressed": "#000000",
            "accent_soft": "#f3f4f6",
            "accent_ink": "#111827",
            "accent_disabled": "#c7c9cf",
            "accent_2": "#4b5563",
            "accent_2_soft": "#f3f4f6",
            "gold": "#b45309",
            "gold_soft": "#fef3c7",
            "selection": "#e5e7eb",
            "selection_ink": "#111827",
            "danger": "#dc2626",
            "danger_hover": "#b91c1c",
            "danger_soft": "#fef2f2",
            "danger_line": "#fecaca",
            "danger_line_active": "#fca5a5",
            "success": "#15803d",
            "success_soft": "#f0fdf4",
            "warning": "#b45309",
            "warning_soft": "#fffbeb",
        },
        "background": {"kind": "solid", "colors": ["#f4f4f5"], "angle": 135, "style": "aurora"},
        "glass": {"enabled": False, "strength": 55},
        "animation": {"enabled": True, "speed": 40, "pulse": True},
    },
    "forest": {
        "label_key": "appearance.preset.forest",
        "palette": {
            "background": "#eef5ef",
            "surface": "#ffffff",
            "surface_alt": "#f6faf7",
            "surface_soft": "#e8f2ec",
            "card_shadow": "#d5e3da",
            "line": "#dbe7df",
            "line_strong": "#bfd3c6",
            "sidebar": "#173326",
            "sidebar_hover": "#1f4232",
            "sidebar_active": "#28503e",
            "sidebar_active_text": "#ffffff",
            "sidebar_title": "#ffffff",
            "sidebar_text": "#dcefe4",
            "sidebar_muted": "#8fb3a0",
            "sidebar_line": "#2c4a3c",
            "sidebar_online": "#7dd3a8",
            "ink": "#16281f",
            "muted": "#4f6a5c",
            "subtle": "#8aa394",
            "on_accent": "#ffffff",
            "on_accent_disabled": "#f1faf5",
            "accent": "#2f7d5b",
            "accent_hover": "#276b4e",
            "accent_pressed": "#1f5940",
            "accent_soft": "#e3f3ea",
            "accent_ink": "#1f5a41",
            "accent_disabled": "#9cc7b3",
            "accent_2": "#6b8f4e",
            "accent_2_soft": "#eef5e4",
            "gold": "#c08a3e",
            "gold_soft": "#faf1e0",
            "selection": "#d8ecdf",
            "selection_ink": "#1c4a35",
            "danger": "#cf4b4b",
            "danger_hover": "#b63c3c",
            "danger_soft": "#fbeaea",
            "danger_line": "#f0cccc",
            "danger_line_active": "#e6b2b2",
            "success": "#2f8f5b",
            "success_soft": "#e2f4e9",
            "warning": "#b45309",
            "warning_soft": "#fdf3e2",
        },
        "background": {
            "kind": "dynamic",
            "colors": ["#dff1e6", "#b7d8c4", "#e9f5ee"],
            "angle": 160,
            "style": "aurora",
        },
        "glass": {"enabled": True, "strength": 65},
        "animation": {"enabled": True, "speed": 25, "pulse": True},
    },
    "starry": {
        "label_key": "appearance.preset.starry",
        "palette": {
            "background": "#0d0b1e",
            "surface": "#17142f",
            "surface_alt": "#1e1a3a",
            "surface_soft": "#252045",
            "card_shadow": "#080614",
            "line": "#2c2752",
            "line_strong": "#453e78",
            "sidebar": "#0b0918",
            "sidebar_hover": "#1a1634",
            "sidebar_active": "#2b2456",
            "sidebar_active_text": "#ffffff",
            "sidebar_title": "#ffffff",
            "sidebar_text": "#e6e1ff",
            "sidebar_muted": "#9a92c9",
            "sidebar_line": "#2a2550",
            "sidebar_online": "#a78bfa",
            "ink": "#ece9ff",
            "muted": "#b3abd9",
            "subtle": "#8078ad",
            "on_accent": "#ffffff",
            "on_accent_disabled": "#f3f0ff",
            "accent": "#8b6cf6",
            "accent_hover": "#9d82ff",
            "accent_pressed": "#7555e0",
            "accent_soft": "#2a2354",
            "accent_ink": "#cabfff",
            "accent_disabled": "#4a4083",
            "accent_2": "#38bdf8",
            "accent_2_soft": "#17324a",
            "gold": "#f5c26b",
            "gold_soft": "#3a2f1b",
            "selection": "#3a2f7a",
            "selection_ink": "#e9e4ff",
            "danger": "#fb7185",
            "danger_hover": "#f43f5e",
            "danger_soft": "#3a1c2a",
            "danger_line": "#5a2c3a",
            "danger_line_active": "#7a3a4c",
            "success": "#34d399",
            "success_soft": "#163a2e",
            "warning": "#fbbf24",
            "warning_soft": "#3a2f17",
        },
        "background": {
            "kind": "dynamic",
            "colors": ["#0d0b1e", "#2a1f5c", "#1b3a6b"],
            "angle": 135,
            "style": "stars",
        },
        "glass": {"enabled": True, "strength": 55},
        "animation": {"enabled": True, "speed": 35, "pulse": True},
    },
    "cyber": {
        "label_key": "appearance.preset.cyber",
        "palette": {
            "background": "#070a14",
            "surface": "#0d1424",
            "surface_alt": "#111b30",
            "surface_soft": "#16233d",
            "card_shadow": "#03060c",
            "line": "#1c2c47",
            "line_strong": "#2e4468",
            "sidebar": "#060912",
            "sidebar_hover": "#101c30",
            "sidebar_active": "#1b2b4d",
            "sidebar_active_text": "#ffffff",
            "sidebar_title": "#ffffff",
            "sidebar_text": "#d8ecff",
            "sidebar_muted": "#7e9bbd",
            "sidebar_line": "#1b2b45",
            "sidebar_online": "#22d3ee",
            "ink": "#e6f4ff",
            "muted": "#9db8d6",
            "subtle": "#6c88a8",
            "on_accent": "#04121a",
            "on_accent_disabled": "#0a2230",
            "accent": "#22d3ee",
            "accent_hover": "#67e8f9",
            "accent_pressed": "#06b6d4",
            "accent_soft": "#0d2b3a",
            "accent_ink": "#7ee7f5",
            "accent_disabled": "#1d4a5a",
            "accent_2": "#f472b6",
            "accent_2_soft": "#3a1a2d",
            "gold": "#fbbf24",
            "gold_soft": "#3a2f14",
            "selection": "#164a5e",
            "selection_ink": "#e6fbff",
            "danger": "#fb7185",
            "danger_hover": "#f43f5e",
            "danger_soft": "#3a1a24",
            "danger_line": "#5c2836",
            "danger_line_active": "#7c3348",
            "success": "#34d399",
            "success_soft": "#12382c",
            "warning": "#fbbf24",
            "warning_soft": "#3a2f14",
        },
        "background": {
            "kind": "dynamic",
            "colors": ["#071226", "#3a0f4f", "#022c3a"],
            "angle": 135,
            "style": "aurora",
        },
        "glass": {"enabled": True, "strength": 60},
        "animation": {"enabled": True, "speed": 55, "pulse": True},
    },
}


# ---------------------------------------------------------------------------
# Colour helpers
# ---------------------------------------------------------------------------

_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6}|[0-9a-fA-F]{3})$")
_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def normalize_color(value: Any) -> str | None:
    """Return ``#rrggbb`` (lowercase) for a hex colour, ``None`` otherwise."""
    if not isinstance(value, str):
        return None
    match = _HEX_RE.match(value.strip())
    if match is None:
        return None
    digits = match.group(1).lower()
    if len(digits) == 3:
        digits = "".join(char * 2 for char in digits)
    return f"#{digits}"


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    color = normalize_color(value)
    if color is None:
        raise ValueError(f"Not a hex colour: {value!r}")
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def rgb_to_hex(rgb: Sequence[int]) -> str:
    red, green, blue = (max(0, min(255, round(part))) for part in rgb[:3])
    return f"#{red:02x}{green:02x}{blue:02x}"


def mix(first: str, second: str, amount: float) -> str:
    """Blend ``first`` toward ``second``; ``amount`` 0 keeps first, 1 returns second."""
    amount = max(0.0, min(1.0, float(amount)))
    a = hex_to_rgb(first)
    b = hex_to_rgb(second)
    return rgb_to_hex([a[i] + (b[i] - a[i]) * amount for i in range(3)])


def lighten(color: str, amount: float) -> str:
    return mix(color, "#ffffff", amount)


def darken(color: str, amount: float) -> str:
    return mix(color, "#000000", amount)


def luminance(color: str) -> float:
    """Relative luminance in ``0..1`` (sRGB weights)."""
    red, green, blue = (part / 255.0 for part in hex_to_rgb(color))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _clamp(value: Any, low: float, high: float, fallback: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return fallback
    if math.isnan(number) or math.isinf(number):
        return fallback
    return max(low, min(high, number))


def _average_hex(colors: Sequence[str]) -> str:
    valid = [color for color in (normalize_color(item) for item in colors) if color]
    if not valid:
        return DEFAULTS["background"]
    total = [0.0, 0.0, 0.0]
    for color in valid:
        rgb = hex_to_rgb(color)
        for index in range(3):
            total[index] += rgb[index]
    return rgb_to_hex([part / len(valid) for part in total])


def _safe_relative_path(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip().replace("\\", "/")
    if not text or text.startswith("/") or _DRIVE_RE.match(text):
        return None
    parts = [part for part in text.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        return None
    return "/".join(parts)


# ---------------------------------------------------------------------------
# Appearance state
# ---------------------------------------------------------------------------


@dataclass
class AppearanceState:
    """Everything the user can customise, persisted as ``appearance.json``."""

    preset: str = DEFAULT_PRESET
    palette: dict[str, str] = field(default_factory=dict)
    background: dict[str, Any] = field(default_factory=lambda: _default_background())
    glass: dict[str, Any] = field(default_factory=lambda: dict(DEFAULT_GLASS))
    animation: dict[str, Any] = field(default_factory=lambda: dict(DEFAULT_ANIMATION))
    version: int = 1

    # -- construction ---------------------------------------------------------
    @classmethod
    def from_preset(cls, key: str) -> AppearanceState:
        preset_key = key if key in PRESETS else DEFAULT_PRESET
        preset = PRESETS[preset_key]
        background = _default_background()
        background.update(preset.get("background", {}))
        background["colors"] = list(background["colors"])[:3]
        glass = dict(DEFAULT_GLASS)
        glass.update(preset.get("glass", {}))
        animation = dict(DEFAULT_ANIMATION)
        animation.update(preset.get("animation", {}))
        return cls(
            preset=preset_key,
            palette={},
            background=background,
            glass=glass,
            animation=animation,
            version=1,
        )

    @classmethod
    def from_dict(cls, data: Any) -> AppearanceState:
        if not isinstance(data, dict):
            return cls.from_preset(DEFAULT_PRESET)
        preset_key = data.get("preset")
        if not isinstance(preset_key, str) or preset_key not in PRESETS:
            preset_key = DEFAULT_PRESET
        state = cls.from_preset(preset_key)

        raw_palette = data.get("palette")
        if isinstance(raw_palette, dict):
            for key, value in raw_palette.items():
                color = normalize_color(value)
                if key in DEFAULTS and color is not None:
                    state.palette[str(key)] = color

        raw_background = data.get("background")
        if isinstance(raw_background, dict):
            kind = raw_background.get("kind")
            if kind in BACKGROUND_KINDS:
                state.background["kind"] = kind
            raw_colors = raw_background.get("colors")
            if isinstance(raw_colors, list):
                parsed = [
                    color for color in (normalize_color(item) for item in raw_colors) if color
                ][:3]
                if parsed:
                    state.background["colors"] = parsed
            if "angle" in raw_background:
                state.background["angle"] = round(
                    _clamp(raw_background["angle"], 0, 360, state.background["angle"])
                )
            image = _safe_relative_path(raw_background.get("image"))
            if image is not None:
                state.background["image"] = image
            style = raw_background.get("style")
            if style in DYNAMIC_STYLES:
                state.background["style"] = style
            if isinstance(raw_background.get("paused"), bool):
                state.background["paused"] = raw_background["paused"]
            if state.background["kind"] == "image" and not state.background["image"]:
                state.background["kind"] = "solid"

        raw_glass = data.get("glass")
        if isinstance(raw_glass, dict):
            if isinstance(raw_glass.get("enabled"), bool):
                state.glass["enabled"] = raw_glass["enabled"]
            if "strength" in raw_glass:
                state.glass["strength"] = round(
                    _clamp(raw_glass["strength"], 0, 100, state.glass["strength"])
                )

        raw_animation = data.get("animation")
        if isinstance(raw_animation, dict):
            if isinstance(raw_animation.get("enabled"), bool):
                state.animation["enabled"] = raw_animation["enabled"]
            if "speed" in raw_animation:
                state.animation["speed"] = round(
                    _clamp(raw_animation["speed"], 5, 100, state.animation["speed"])
                )
            if isinstance(raw_animation.get("pulse"), bool):
                state.animation["pulse"] = raw_animation["pulse"]
        return state

    # -- serialisation --------------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "preset": self.preset,
            "palette": dict(self.palette),
            "background": {**self.background, "colors": list(self.background["colors"])},
            "glass": dict(self.glass),
            "animation": dict(self.animation),
        }

    def copy(self) -> AppearanceState:
        return AppearanceState.from_dict(self.to_dict())

    @classmethod
    def load(cls, path: str | os.PathLike[str]) -> AppearanceState:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return cls.from_preset(DEFAULT_PRESET)
        return cls.from_dict(data)

    def save(self, path: str | os.PathLike[str]) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        temporary.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(temporary, target)

    # -- queries --------------------------------------------------------------
    def is_custom(self) -> bool:
        base = AppearanceState.from_preset(self.preset)
        return bool(
            self.palette
            or self.background != base.background
            or self.glass != base.glass
            or self.animation != base.animation
        )

    def background_kind(self) -> str:
        return str(self.background.get("kind", "solid"))

    def background_colors(self) -> list[str]:
        colors = [
            color
            for color in (normalize_color(item) for item in self.background["colors"])
            if color
        ]
        return colors or [DEFAULTS["background"]]


def _default_background() -> dict[str, Any]:
    background = {**DEFAULT_BACKGROUND, "colors": list(DEFAULT_BACKGROUND["colors"])}
    return background


# ---------------------------------------------------------------------------
# Background sampling and palette derivation
# ---------------------------------------------------------------------------


@lru_cache(maxsize=24)
def _sample_image_file(path: str, mtime_ns: int, size: int) -> tuple[str, str] | None:
    """Return ``(average, accent)`` for an image file; cached by stat signature."""
    del mtime_ns, size  # part of the cache key only
    if Image is None:
        return None
    try:
        with Image.open(path) as raw:
            raw = ImageOps.exif_transpose(raw)
            image = raw.convert("RGB")
            image.thumbnail((32, 32))
            flattened = getattr(image, "get_flattened_data", None)
            pixels = list(flattened() if callable(flattened) else image.getdata())
    except Exception:
        return None
    if not pixels:
        return None
    count = len(pixels)
    average = [sum(pixel[index] for pixel in pixels) / count for index in range(3)]
    average_hex = rgb_to_hex(average)
    accent_pixel = max(
        pixels,
        key=lambda pixel: (max(pixel) - min(pixel)) * 2 + sum(pixel) / 3.0,
    )
    accent_hex = mix(average_hex, rgb_to_hex(accent_pixel), 0.65)
    return average_hex, accent_hex


def _sample_background(
    state: AppearanceState, base: dict[str, str], data_dir: Path | None
) -> tuple[str, str]:
    background = state.background
    colors = state.background_colors()
    kind = state.background_kind()
    if kind == "solid":
        return colors[0], colors[0]
    if kind == "image":
        image = _safe_relative_path(background.get("image"))
        if image and data_dir is not None:
            path = Path(data_dir) / image
            try:
                stat = path.stat()
            except OSError:
                stat = None
            if stat is not None and path.is_file():
                sampled = _sample_image_file(str(path), stat.st_mtime_ns, stat.st_size)
                if sampled is not None:
                    return sampled
        return _average_hex(colors), colors[-1]
    primary = _average_hex(colors)
    secondary = colors[-1]
    if kind == "dynamic" and background.get("style") == "stars":
        primary = darken(primary, 0.25)
        secondary = darken(secondary, 0.25)
    if kind == "gradient":
        return primary, secondary
    return primary, secondary


def derive_colors(
    state: AppearanceState | dict[str, Any],
    *,
    data_dir: str | os.PathLike[str] | None = None,
    phase: float | None = None,
) -> dict[str, str]:
    """Resolve the final palette for ``state``.

    Priority: explicit user colours (``state.palette``) > preset/derived glass
    colours > :data:`DEFAULTS`.  ``phase`` (radians) softly breathes the glass
    tint so a running background can pulse the surfaces; ``None`` is static.
    """
    if not isinstance(state, AppearanceState):
        state = AppearanceState.from_dict(state)
    preset = PRESETS.get(state.preset, PRESETS[DEFAULT_PRESET])
    base: dict[str, str] = dict(DEFAULTS)
    base.update({key: value for key, value in preset.get("palette", {}).items() if key in DEFAULTS})
    palette: dict[str, str] = dict(base)

    directory = Path(data_dir) if data_dir is not None else None
    primary, _secondary = _sample_background(state, base, directory)
    glass = state.glass
    if glass["enabled"]:
        strength = _clamp(glass["strength"], 0, 100, 55) / 100.0
        tint = primary
        if phase is not None:
            tint = lighten(tint, 0.035 * math.sin(phase * 0.9))
        dark = luminance(base["surface"]) < 0.45
        # Dark themes get a subdued tint so light wallpapers never wash out text.
        glass_tint = mix(tint, base["surface"], 0.6) if dark else mix(tint, base["surface"], 0.15)
        opacity = 0.62 + 0.28 * strength
        surface = mix(glass_tint, base["surface"], opacity)
        palette["surface"] = surface
        palette["background"] = mix(glass_tint, base["background"], 0.34 + 0.26 * strength)
        palette["surface_alt"] = mix(glass_tint, base["surface_alt"], opacity * 0.92)
        palette["surface_soft"] = mix(glass_tint, base["surface_soft"], 0.5 + 0.22 * strength)
        palette["sidebar"] = mix(glass_tint, base["sidebar"], 0.8)
        palette["sidebar_hover"] = mix(glass_tint, base["sidebar_hover"], 0.72)
        palette["sidebar_active"] = mix(glass_tint, base["sidebar_active"], 0.68)
        palette["sidebar_line"] = mix(glass_tint, base["sidebar_line"], 0.62)
        palette["line"] = mix(glass_tint, base["line"], 0.84)
        palette["line_strong"] = mix(glass_tint, base["line_strong"], 0.84)
        palette["card_shadow"] = mix(surface, base["card_shadow"], 0.5)
        palette["selection"] = mix(glass_tint, base["selection"], 0.7 + 0.15 * strength)
        for soft in (
            "accent_soft",
            "accent_2_soft",
            "gold_soft",
            "danger_soft",
            "success_soft",
            "warning_soft",
        ):
            palette[soft] = mix(glass_tint, base[soft], 0.72)

    for token, value in state.palette.items():
        color = normalize_color(value)
        if token in palette and color is not None:
            palette[token] = color
    return palette


# ---------------------------------------------------------------------------
# Background rendering
# ---------------------------------------------------------------------------


def gradient_image(
    size: tuple[int, int], colors: Sequence[str], angle: float = 135.0
) -> Image.Image | None:
    """Render a multi-stop linear gradient.  ``angle`` is measured clockwise from +x."""
    if Image is None:
        return None
    width, height = max(1, int(size[0])), max(1, int(size[1]))
    stops = [color for color in (normalize_color(item) for item in colors) if color]
    if not stops:
        return None
    if len(stops) == 1:
        return Image.new("RGB", (width, height), stops[0])
    scale = min(1.0, 192.0 / max(width, height))
    low_w = max(2, round(width * scale))
    low_h = max(2, round(height * scale))
    rgb_stops = [hex_to_rgb(color) for color in stops]
    theta = math.radians(angle % 360)
    dx, dy = math.cos(theta), math.sin(theta)
    span = max(1e-6, abs(dx) * (low_w - 1) + abs(dy) * (low_h - 1))
    center_x, center_y = (low_w - 1) / 2.0, (low_h - 1) / 2.0
    segments = len(rgb_stops) - 1
    data = bytearray(low_w * low_h * 3)
    index = 0
    for y in range(low_h):
        for x in range(low_w):
            t = ((x - center_x) * dx + (y - center_y) * dy) / span + 0.5
            t = 0.0 if t < 0.0 else 1.0 if t > 1.0 else t
            position = t * segments
            segment = min(segments - 1, int(position))
            fraction = position - segment
            first = rgb_stops[segment]
            second = rgb_stops[segment + 1]
            data[index] = round(first[0] + (second[0] - first[0]) * fraction)
            data[index + 1] = round(first[1] + (second[1] - first[1]) * fraction)
            data[index + 2] = round(first[2] + (second[2] - first[2]) * fraction)
            index += 3
    low = Image.frombytes("RGB", (low_w, low_h), bytes(data))
    if (low_w, low_h) != (width, height):
        low = low.resize((width, height), Image.Resampling.BILINEAR)
    return low


def cover_image(path: str | os.PathLike[str], size: tuple[int, int]) -> Image.Image | None:
    """Open an image file and centre-crop it to cover ``size``."""
    if Image is None:
        return None
    try:
        with Image.open(path) as raw:
            image = ImageOps.exif_transpose(raw).convert("RGB")
    except Exception:
        return None
    try:
        return ImageOps.fit(
            image,
            (max(1, int(size[0])), max(1, int(size[1]))),
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.5),
        )
    except Exception:
        return None


@lru_cache(maxsize=64)
def _radial_mask(diameter: int, power: float = 1.6) -> Image.Image | None:
    if Image is None:
        return None
    side = max(8, int(diameter))
    mask = ImageOps.invert(Image.radial_gradient("L"))
    mask = mask.point(lambda value: int((value / 255.0) ** power * 255 * 0.8))
    return mask.resize((side, side), Image.Resampling.BILINEAR)


def _dynamic_colors(colors: Sequence[str]) -> list[tuple[int, int, int]]:
    return [hex_to_rgb(color) for color in colors if normalize_color(color)]


def aurora_frame(
    size: tuple[int, int], colors: Sequence[str], phase: float, angle: float = 145.0
) -> Image.Image | None:
    """Soft drifting colour clouds over a gradient (computed at low resolution)."""
    if Image is None or ImageEnhance is None:
        return None
    width, height = max(2, int(size[0])), max(2, int(size[1]))
    low_w = 96
    low_h = max(32, round(low_w * height / width))
    base = gradient_image((low_w, low_h), colors, angle)
    if base is None:
        return None
    base = ImageEnhance.Brightness(base).enhance(0.92)
    stop_colors = _dynamic_colors(colors)
    for index, rgb in enumerate(stop_colors[:4]):
        radius = (0.5 + 0.14 * math.sin(phase * 0.61 + index * 1.9)) * max(low_w, low_h) * 0.9
        diameter = max(16, int(radius * 2))
        mask = _radial_mask(diameter, 1.6)
        if mask is None:
            continue
        center_x = (0.5 + 0.36 * math.sin(phase * 0.23 + index * 2.1)) * low_w
        center_y = (0.5 + 0.32 * math.cos(phase * 0.19 + index * 1.3)) * low_h
        glow = mix(rgb_to_hex(rgb), "#ffffff", 0.12)
        blob = Image.new("RGB", (diameter, diameter), glow)
        base.paste(blob, (int(center_x - diameter / 2), int(center_y - diameter / 2)), mask)
    return base.resize((width, height), Image.Resampling.BILINEAR)


def flow_frame(
    size: tuple[int, int],
    colors: Sequence[str],
    phase: float,
    base_image: Image.Image | None = None,
    angle: float = 120.0,
) -> Image.Image | None:
    """Pan across an oversized gradient so the colours slowly flow."""
    if Image is None:
        return None
    width, height = max(2, int(size[0])), max(2, int(size[1]))
    base = (
        base_image
        if base_image is not None
        else gradient_image((width * 2, height * 2), colors, angle)
    )
    if base is None:
        return None
    max_x = max(0, base.width - width)
    max_y = max(0, base.height - height)
    offset_x = (0.5 + 0.5 * math.sin(phase * 0.37)) * max_x
    offset_y = (0.5 + 0.5 * math.cos(phase * 0.29)) * max_y
    left = int(offset_x)
    top = int(offset_y)
    return base.crop((left, top, left + width, top + height))


def stars_frame(
    size: tuple[int, int],
    colors: Sequence[str],
    phase: float,
    base_image: Image.Image | None = None,
    angle: float = 135.0,
    count: int = 72,
) -> Image.Image | None:
    """Twinkling stars over a darkened gradient."""
    if Image is None or ImageDraw is None:
        return None
    width, height = max(2, int(size[0])), max(2, int(size[1]))
    base = (
        base_image
        if base_image is not None
        else gradient_image(size, [darken(color, 0.45) for color in colors], angle)
    )
    if base is None:
        return None
    frame = base.copy()
    draw = ImageDraw.Draw(frame)
    seed = zlib.crc32("".join(str(color) for color in colors).encode("utf-8"))
    rng = random.Random(seed)
    star_tint = lighten(colors[0], 0.75) if colors else "#dfe8ff"
    for index in range(count):
        x = rng.random() * width
        y = rng.random() * height
        radius = rng.choice((1, 1, 1, 2, 2, 3))
        rate = 0.8 + rng.random() * 0.7
        offset = rng.random() * math.tau
        brightness = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(phase * rate + offset))
        drift = 6.0 * math.sin(phase * 0.2 + index * 0.37)
        color = mix(star_tint, "#ffffff", brightness)
        px, py = x + drift, y
        draw.ellipse((px - radius, py - radius, px + radius, py + radius), fill=color)
    return frame


# ---------------------------------------------------------------------------
# Tk widgets
# ---------------------------------------------------------------------------

# Priority lists: a colour shared by several tokens maps to the first match.
_BG_TOKENS: tuple[str, ...] = (
    "surface",
    "background",
    "sidebar",
    "sidebar_active",
    "sidebar_hover",
    "surface_alt",
    "surface_soft",
    "accent",
    "accent_hover",
    "accent_pressed",
    "accent_soft",
    "accent_2",
    "accent_2_soft",
    "accent_disabled",
    "gold",
    "gold_soft",
    "line",
    "line_strong",
    "card_shadow",
    "danger",
    "danger_hover",
    "danger_soft",
    "danger_line",
    "danger_line_active",
    "success_soft",
    "warning_soft",
    "selection",
    "sidebar_line",
)
_FG_TOKENS: tuple[str, ...] = (
    "ink",
    "muted",
    "subtle",
    "sidebar_text",
    "sidebar_muted",
    "accent",
    "accent_hover",
    "accent_pressed",
    "accent_ink",
    "accent_2",
    "gold",
    "danger",
    "danger_hover",
    "danger_line",
    "sidebar_online",
    "selection_ink",
    "on_accent",
    "on_accent_disabled",
    "sidebar_active_text",
    "sidebar_title",
    "success",
    "warning",
)
_BORDER_TOKENS: tuple[str, ...] = (
    "line",
    "line_strong",
    "accent",
    "sidebar_line",
    "surface",
    "surface_alt",
    "card_shadow",
    "danger_line",
    "danger_line_active",
    "gold",
    "background",
)
_SELECTION_TOKENS: tuple[str, ...] = ("selection",)
_SELECTION_FG_TOKENS: tuple[str, ...] = ("selection_ink",)
_INK_TOKENS: tuple[str, ...] = ("ink",)

_ROLE_TOKENS: dict[str, tuple[str, ...]] = {
    "bg": _BG_TOKENS,
    "fg": _FG_TOKENS,
    "border": _BORDER_TOKENS,
    "selection": _SELECTION_TOKENS,
    "selection_fg": _SELECTION_FG_TOKENS,
    "ink": _INK_TOKENS,
}


def _unique(items: Iterable[str]) -> tuple[str, ...]:
    seen: dict[str, None] = {}
    for item in items:
        seen.setdefault(item, None)
    return tuple(seen)


_ITEM_TOKENS: tuple[str, ...] = _unique((*_BG_TOKENS, *_FG_TOKENS, *_SELECTION_TOKENS, "on_accent"))

_OPTION_ROLES: dict[str, str] = {
    "background": "bg",
    "bg": "bg",
    "activebackground": "bg",
    "inactivebackground": "bg",
    "readonlybackground": "bg",
    "selectcolor": "bg",
    "troughcolor": "bg",
    "highlightbackground": "border",
    "highlightcolor": "border",
    "foreground": "fg",
    "fg": "fg",
    "activeforeground": "fg",
    "disabledforeground": "fg",
    "inactiveforeground": "fg",
    "insertbackground": "ink",
    "selectbackground": "selection",
    "selectforeground": "selection_fg",
}

PULSE_INTERVAL = 1.15


def _role_map(
    tokens: Sequence[str],
    old: dict[str, str],
    new: dict[str, str],
    allowed: set[str] | None,
) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for token in tokens:
        if allowed is not None and token not in allowed:
            continue
        old_value = old.get(token)
        new_value = new.get(token)
        if old_value is None or new_value is None or old_value == new_value:
            continue
        mapping.setdefault(old_value, new_value)
    return mapping


class BackdropCanvas(tk.Canvas):
    """Full-window wallpaper drawn behind the glass panels."""

    def __init__(self, root: tk.Misc, manager: ThemeManager):
        super().__init__(
            root,
            highlightthickness=0,
            bd=0,
            background=manager.palette.get("background", DEFAULTS["background"]),
        )
        self.manager = manager
        self._theme_managed = True
        self._state = manager.state
        self._photo: Any = None
        self._item: int | None = None
        self._size: tuple[int, int] = (0, 0)
        self._phase = 0.0
        self._job: str | None = None
        self._resize_job: str | None = None
        self._started = False
        self._last_tick = 0.0
        self._last_pulse = 0.0
        self._base_key: Any = None
        self._base_image: Any = None
        self._static_key: Any = None
        self._static_image: Any = None
        self._frames = 0
        self.bind("<Configure>", self._on_configure)
        self.bind("<Map>", self._on_map, add="+")
        self.bind("<Destroy>", self._on_destroy, add="+")

    # -- geometry ---------------------------------------------------------------
    def _keep_bottom(self) -> None:
        """Lower the canvas window itself (``Canvas.lower`` is the item command)."""
        with contextlib.suppress(tk.TclError):
            self.tk.call("lower", self._w)

    def _on_map(self, _event: tk.Event) -> None:
        # Tk raises a freshly mapped window above its siblings; push the wallpaper
        # back to the bottom now that it is actually visible.
        self._keep_bottom()

    def _on_configure(self, event: tk.Event) -> None:
        size = (int(event.width), int(event.height))
        if size == self._size:
            return
        self._size = size
        if self._resize_job is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(self._resize_job)
        with contextlib.suppress(tk.TclError):
            self._resize_job = self.after(110, self._apply_resize)

    def _apply_resize(self) -> None:
        self._resize_job = None
        self._base_key = None
        self._base_image = None
        self._static_key = None
        self._static_image = None
        self._render()

    def _on_destroy(self, _event: tk.Event) -> None:
        self.stop()
        if self._resize_job is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(self._resize_job)
            self._resize_job = None

    # -- state ------------------------------------------------------------------
    def update_state(self, state: AppearanceState) -> None:
        self._state = state
        self._base_key = None
        self._base_image = None
        self._static_key = None
        self._static_image = None
        if self._should_animate():
            self.start()
        else:
            self.stop()
        self._render()

    def is_animating(self) -> bool:
        return self._started and self._should_animate()

    def should_animate(self) -> bool:
        return self._should_animate()

    def _should_animate(self) -> bool:
        state = self._state
        return (
            state.background["kind"] == "dynamic"
            and bool(state.animation["enabled"])
            and not bool(state.background["paused"])
        )

    # -- animation loop -------------------------------------------------------
    def start(self) -> None:
        if self._started or not self._should_animate():
            return
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        self._started = True
        self._last_tick = time.monotonic()
        self._last_pulse = self._last_tick
        if self._job is None:
            with contextlib.suppress(tk.TclError):
                self._job = self.after(1, self._tick)

    def stop(self) -> None:
        self._started = False
        if self._job is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(self._job)
            self._job = None

    def _tick(self) -> None:
        self._job = None
        try:
            if not self._started or not self.winfo_exists():
                return
        except tk.TclError:
            self._started = False
            return
        if not self._should_animate():
            self._started = False
            return
        now = time.monotonic()
        dt = min(0.3, max(0.0, now - self._last_tick)) if self._last_tick else 1 / 8
        self._last_tick = now
        speed = _clamp(self._state.animation["speed"], 5, 100, 40) / 50.0
        self._phase += dt * speed
        self._render()
        if (
            self._state.glass["enabled"]
            and bool(self._state.animation.get("pulse", True))
            and now - self._last_pulse >= PULSE_INTERVAL
        ):
            self._last_pulse = now
            with contextlib.suppress(Exception):
                self.manager.pulse(self._phase)
        if self._started and self._should_animate():
            fps = max(4, min(12, 6 + round((speed - 0.1) / 1.9 * 6)))
            with contextlib.suppress(tk.TclError):
                self._job = self.after(int(1000 / fps), self._tick)

    # -- rendering --------------------------------------------------------------
    def _image_path(self, relative: str) -> Path | None:
        return self.manager.resolve_image(relative)

    def _render(self) -> None:
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        width, height = self._size
        if width < 2 or height < 2:
            width, height = self.winfo_width(), self.winfo_height()
            self._size = (width, height)
        if width < 2 or height < 2:
            return
        self._keep_bottom()
        self._frames += 1
        state = self._state
        background = state.background
        kind = str(background.get("kind", "solid"))
        colors = state.background_colors()
        if kind == "solid":
            color = colors[0]
            if self._item is not None:
                with contextlib.suppress(tk.TclError):
                    self.delete(self._item)
                self._item = None
            self._photo = None
            with contextlib.suppress(tk.TclError):
                self.configure(background=color)
            return
        image = self._frame_image(kind, background, colors, (width, height))
        fallback = self.manager.palette.get("background", DEFAULTS["background"])
        with contextlib.suppress(tk.TclError):
            self.configure(background=fallback)
        if image is None or ImageTk is None:
            return
        try:
            photo = ImageTk.PhotoImage(image)
        except Exception:
            return
        with contextlib.suppress(tk.TclError):
            if self._item is None:
                self._item = self.create_image(0, 0, anchor="nw", image=photo, tags=("backdrop",))
            else:
                self.itemconfigure(self._item, image=photo)
            self.tag_lower(self._item)
        self._photo = photo

    def _frame_image(
        self,
        kind: str,
        background: dict[str, Any],
        colors: list[str],
        size: tuple[int, int],
    ) -> Any:
        angle = _clamp(background.get("angle", 135), 0, 360, 135)
        if kind == "gradient":
            key = ("gradient", tuple(colors), angle, size)
            if key != self._static_key:
                self._static_image = gradient_image(size, colors, angle)
                self._static_key = key
            return self._static_image
        if kind == "image":
            path = self._image_path(str(background.get("image") or ""))
            stamp = None
            if path is not None:
                with contextlib.suppress(OSError):
                    stamp = path.stat().st_mtime_ns
            key = ("image", str(path), stamp, tuple(colors), angle, size)
            if key != self._static_key:
                image = cover_image(path, size) if path is not None else None
                if image is None:
                    image = gradient_image(size, colors, angle)
                self._static_image = image
                self._static_key = key
            return self._static_image
        if kind != "dynamic":
            return None
        style = str(background.get("style", "aurora"))
        if style == "flow":
            key = ("flow", tuple(colors), angle, size)
            if key != self._base_key:
                self._base_image = gradient_image((size[0] * 2, size[1] * 2), colors, angle)
                self._base_key = key
            return flow_frame(size, colors, self._phase, self._base_image, angle)
        if style == "stars":
            key = ("stars", tuple(colors), angle, size)
            if key != self._base_key:
                self._base_image = gradient_image(
                    size, [darken(color, 0.45) for color in colors], angle
                )
                self._base_key = key
            return stars_frame(size, colors, self._phase, self._base_image, angle)
        return aurora_frame(size, colors, self._phase, angle)


class ThemeManager:
    """Owns the appearance state, persists it and restyles live widgets."""

    def __init__(
        self,
        app: Any,
        *,
        data_dir: str | os.PathLike[str] | None = None,
        state: AppearanceState | None = None,
    ):
        self.app = app
        runtime = getattr(app, "runtime", None)
        resolved = data_dir or getattr(runtime, "data_dir", None) or "."
        self.data_dir = Path(resolved)
        self.path = self.data_dir / "appearance.json"
        self.state = state if state is not None else AppearanceState.load(self.path)
        self.palette: dict[str, str] = derive_colors(self.state, data_dir=self.data_dir)
        # Palette that hidden pages still carry: pulse updates skip unmapped pages,
        # and ``sync_subtree`` brings them forward when they are shown again.
        self._tree_palette: dict[str, str] = dict(self.palette)
        self.backdrop: BackdropCanvas | None = None
        self._listeners: list[Callable[[], None]] = []
        self._save_job: str | None = None
        self._refresh_job: str | None = None
        self._pending_restart = False
        self._dirty = False
        self.last_save_error: str | None = None
        self.last_apply_ms = 0.0
        self._apply_colors(self.palette)

    # -- helpers ---------------------------------------------------------------
    @property
    def _root(self) -> tk.Misc | None:
        root = getattr(self.app, "root", None)
        return root if isinstance(root, tk.Misc) else None

    def _apply_colors(self, palette: dict[str, str]) -> None:
        for token, default in DEFAULTS.items():
            COLORS[token] = palette.get(token, default)

    def _run_after(self, delay: int, callback: Callable[[], None]) -> str | None:
        root = self._root
        if root is None:
            return None
        try:
            if not root.winfo_exists():
                return None
            return root.after(delay, callback)
        except tk.TclError:
            return None

    def _cancel_handle(self, handle: str | None) -> None:
        if handle is None:
            return
        root = self._root
        if root is None:
            return
        with contextlib.suppress(tk.TclError):
            root.after_cancel(handle)

    def resolve_image(self, relative: str) -> Path | None:
        safe = _safe_relative_path(relative)
        if safe is None:
            return None
        path = self.data_dir / safe
        return path if path.is_file() else None

    def add_listener(self, callback: Callable[[], None]) -> None:
        if callback not in self._listeners:
            self._listeners.append(callback)

    def remove_listener(self, callback: Callable[[], None]) -> None:
        with contextlib.suppress(ValueError):
            self._listeners.remove(callback)

    def _notify(self) -> None:
        for callback in list(self._listeners):
            with contextlib.suppress(Exception):
                callback()

    # -- lifecycle --------------------------------------------------------------
    def attach(self, app: Any | None = None) -> BackdropCanvas | None:
        if app is not None:
            self.app = app
        root = self._root
        if root is None or self.backdrop is not None:
            return self.backdrop
        try:
            root.update_idletasks()
        except tk.TclError:
            return None
        self.backdrop = BackdropCanvas(root, self)
        self.backdrop.place(x=0, y=0, relwidth=1, relheight=1)
        self.backdrop._keep_bottom()
        self.backdrop.update_state(self.state)
        return self.backdrop

    def rebind(self, data_dir: str | os.PathLike[str]) -> None:
        """Switch to another data directory (demo <-> real), loading its theme."""
        directory = Path(data_dir)
        new_path = directory / "appearance.json"
        if new_path != self.path:
            self.flush_save()
            self._cancel_jobs()
            if self.backdrop is not None:
                self.backdrop.stop()
            self.data_dir = directory
            self.path = new_path
            self.state = AppearanceState.load(self.path)
            self.commit(restart=True, persist=False)
        else:
            self.commit(restart=True, persist=False)

    def after_rebuild(self) -> None:
        """Re-apply the palette after the app rebuilt its pages and navigation."""
        self.commit(restart=True, persist=False)

    def stop(self) -> None:
        """Stop timers/animations and flush the pending save; called on close."""
        self._cancel_jobs()
        if self.backdrop is not None:
            self.backdrop.stop()
        self.flush_save()

    def _cancel_jobs(self) -> None:
        if self._refresh_job is not None:
            self._cancel_handle(self._refresh_job)
            self._refresh_job = None
        if self._save_job is not None:
            self._cancel_handle(self._save_job)
            self._save_job = None

    # -- persistence ------------------------------------------------------------
    def schedule_save(self, delay: int = 450) -> None:
        self._dirty = True
        if self._save_job is not None:
            self._cancel_handle(self._save_job)
            self._save_job = None
        handle = self._run_after(delay, self._save_job_fired)
        if handle is not None:
            self._save_job = handle

    def _save_job_fired(self) -> None:
        self._save_job = None
        self.save_now()

    def save_now(self) -> bool:
        try:
            self.state.save(self.path)
        except OSError as exc:
            self.last_save_error = str(exc)
            return False
        self._dirty = False
        self.last_save_error = None
        return True

    def flush_save(self) -> None:
        if self._save_job is not None:
            self._cancel_handle(self._save_job)
            self._save_job = None
        if self._dirty:
            self.save_now()

    # -- applying ---------------------------------------------------------------
    def commit(
        self,
        *,
        restart: bool = True,
        persist: bool = True,
        pulse: bool = False,
        phase: float | None = None,
    ) -> None:
        palette = derive_colors(self.state, data_dir=self.data_dir, phase=phase)
        self._apply_palette(palette, pulse=pulse)
        if self.backdrop is not None and restart:
            self.backdrop.update_state(self.state)
        if persist:
            self.schedule_save()
        if not pulse:
            self._notify()

    def request_apply(self, *, restart: bool = False, delay: int = 90) -> None:
        """Coalesce rapid edits (sliders) into one apply + save."""
        self._pending_restart = self._pending_restart or restart
        if self._refresh_job is not None:
            self._cancel_handle(self._refresh_job)
            self._refresh_job = None
        handle = self._run_after(delay, self._flush_refresh)
        if handle is None:
            self._flush_refresh()
        else:
            self._refresh_job = handle

    def _flush_refresh(self) -> None:
        self._refresh_job = None
        restart = self._pending_restart
        self._pending_restart = False
        self.commit(restart=restart)

    def pulse(self, phase: float) -> None:
        if not self.state.glass["enabled"]:
            return
        if self.backdrop is None or not self.backdrop.is_animating():
            return
        palette = derive_colors(self.state, data_dir=self.data_dir, phase=phase)
        allowed = {token for token, value in palette.items() if self.palette.get(token) != value}
        if not allowed:
            return
        self._apply_palette(palette, pulse=True, allowed=allowed)

    def _apply_palette(
        self,
        palette: dict[str, str],
        *,
        pulse: bool = False,
        allowed: set[str] | None = None,
    ) -> None:
        started = time.perf_counter()
        old = dict(self.palette)
        new = {token: normalize_color(palette.get(token)) or DEFAULTS[token] for token in DEFAULTS}
        self.palette = new
        self._apply_colors(new)
        app = self.app
        root = self._root
        style = getattr(app, "_configure_style", None)
        if callable(style):
            with contextlib.suppress(tk.TclError):
                style()
        if allowed is None and pulse:
            allowed = {token for token in new if old.get(token) != new[token]}
        if root is not None:
            try:
                exists = bool(root.winfo_exists())
            except tk.TclError:
                exists = False
            if exists and (allowed is None or allowed):
                self._remap_tree(root, old, new, allowed=allowed, visible_only=pulse)
                with contextlib.suppress(tk.TclError):
                    root.configure(background=new["background"])
        if not pulse:
            self._tree_palette = new
        self.last_apply_ms = (time.perf_counter() - started) * 1000.0

    def sync_subtree(self, widget: tk.Misc) -> None:
        """Bring a freshly shown page up to date after pulses skipped it while hidden."""
        new = self.palette
        base = self._tree_palette
        if base == new:
            return
        stack: list[Any] = [widget]
        while stack:
            node = stack.pop()
            try:
                children = node.winfo_children()
            except tk.TclError:
                continue
            stack.extend(children)
            if node is self.backdrop or getattr(node, "_theme_managed", False):
                continue
            if isinstance(node, ttk.Widget):
                continue
            stored = getattr(node, "_theme_roles", None)
            if isinstance(stored, dict) and stored:
                for option, token in list(stored.items()):
                    if token not in new:
                        continue
                    try:
                        current = normalize_color(node.cget(option))
                    except tk.TclError:
                        continue
                    if current is None or current == new[token]:
                        continue
                    with contextlib.suppress(tk.TclError):
                        node.configure(**{option: new[token]})
            else:
                self._remap_tree(node, base, new, allowed=None, visible_only=False)

    def _hidden_page_roots(self) -> set[Any]:
        """Page frames currently hidden by ``pack_forget`` (skipped by pulse updates)."""
        pages = getattr(self.app, "pages", None)
        hidden: set[Any] = set()
        if isinstance(pages, dict):
            for page in list(pages.values()):
                try:
                    if not page.winfo_ismapped():
                        hidden.add(page)
                except tk.TclError:
                    pass
        return hidden

    def _infer_token(
        self,
        widget: tk.Misc,
        role: str,
        color: str,
        old: dict[str, str],
        new: dict[str, str],
        allowed: set[str] | None,
    ) -> str | None:
        tokens = _ROLE_TOKENS.get(role, ())
        candidates = [
            token
            for token in tokens
            if old.get(token) == color and (allowed is None or token in allowed)
        ]
        if not candidates:
            return None
        if role == "fg" and len(candidates) > 1:
            chosen = self._sidebar_fg_token(widget, old, new, candidates)
            if chosen is not None:
                return chosen
        return candidates[0]

    def _sidebar_fg_token(
        self,
        widget: tk.Misc,
        old: dict[str, str],
        new: dict[str, str],
        candidates: list[str],
    ) -> str | None:
        navigation = getattr(self.app, "navigation", None)
        if navigation is None:
            return None
        node: Any = widget
        inside = False
        while node is not None:
            if node is navigation:
                inside = True
                break
            node = getattr(node, "master", None)
        if not inside:
            return None
        try:
            background = normalize_color(widget.cget("background"))
        except tk.TclError:
            background = None
        # ``background`` may already have been remapped to the new palette during
        # this walk, so match against both the old and new sidebar colours.
        active_backgrounds = (old.get("sidebar_active"), new.get("sidebar_active"))
        sidebar_backgrounds = (old.get("sidebar"), new.get("sidebar"))
        if background in active_backgrounds and "sidebar_active_text" in candidates:
            return "sidebar_active_text"
        if background in sidebar_backgrounds and "sidebar_title" in candidates:
            return "sidebar_title"
        return None

    def _remap_tree(
        self,
        root: tk.Misc,
        old: dict[str, str],
        new: dict[str, str],
        *,
        allowed: set[str] | None,
        visible_only: bool,
    ) -> None:
        maps = {role: _role_map(tokens, old, new, allowed) for role, tokens in _ROLE_TOKENS.items()}
        item_map = _role_map(_ITEM_TOKENS, old, new, allowed)
        hidden = self._hidden_page_roots() if visible_only else set()
        stack: list[Any] = [root]
        while stack:
            widget = stack.pop()
            if widget in hidden:
                continue
            try:
                children = widget.winfo_children()
            except tk.TclError:
                continue
            stack.extend(children)
            if widget is self.backdrop or getattr(widget, "_theme_managed", False):
                continue
            if isinstance(widget, ttk.Widget):
                continue
            if isinstance(widget, tk.Canvas) and item_map:
                self._remap_canvas_items(widget, item_map)
            try:
                options = widget.keys()
            except tk.TclError:
                continue
            stored = getattr(widget, "_theme_roles", None)
            if not isinstance(stored, dict):
                stored = None
            updated: dict[str, str] = {}
            for option in options:
                role = _OPTION_ROLES.get(option)
                if role is None:
                    continue
                try:
                    value = widget.cget(option)
                except tk.TclError:
                    continue
                if not isinstance(value, str):
                    continue
                color = normalize_color(value)
                if color is None:
                    continue
                token: str | None = None
                target: str | None = None
                if stored is not None:
                    remembered = stored.get(option)
                    if (
                        remembered is not None
                        and remembered in new
                        and old.get(remembered) == color
                    ):
                        if allowed is None or remembered in allowed:
                            token = remembered
                            target = new[remembered]
                        else:
                            continue
                if token is None:
                    role_map = maps.get(role, {})
                    if color not in role_map and allowed is not None:
                        continue
                    token = self._infer_token(widget, role, color, old, new, allowed)
                    if token is None:
                        continue
                    target = new[token]
                updated[option] = token
                if target is not None and target != color:
                    with contextlib.suppress(tk.TclError):
                        widget.configure(**{option: target})
            if updated:
                if stored is None:
                    with contextlib.suppress(Exception):
                        widget._theme_roles = updated  # type: ignore[attr-defined]
                else:
                    stored.update(updated)

    def _remap_canvas_items(self, canvas: tk.Canvas, item_map: dict[str, str]) -> None:
        try:
            items = canvas.find_all()
        except tk.TclError:
            return
        for item in items:
            for option in ("fill", "outline"):
                try:
                    value = canvas.itemcget(item, option)
                except tk.TclError:
                    continue
                color = normalize_color(value)
                if color is None:
                    continue
                target = item_map.get(color)
                if target is not None and target != color:
                    with contextlib.suppress(tk.TclError):
                        canvas.itemconfigure(item, **{option: target})

    # -- user actions -----------------------------------------------------------
    def set_color(self, token: str, value: str) -> str:
        if token not in DEFAULTS:
            raise KeyError(token)
        color = normalize_color(value)
        if color is None:
            raise ValueError(f"Not a hex colour: {value!r}")
        self.state.palette[token] = color
        self.commit(restart=False)
        return color

    def reset_color(self, token: str) -> None:
        if token not in DEFAULTS:
            raise KeyError(token)
        if token in self.state.palette:
            self.state.palette.pop(token, None)
            self.commit(restart=False)

    def select_preset(self, key: str) -> AppearanceState:
        if key not in PRESETS:
            raise KeyError(key)
        self.state = AppearanceState.from_preset(key)
        self.commit(restart=True)
        return self.state

    def reset(self) -> AppearanceState:
        return self.select_preset(DEFAULT_PRESET)

    def set_background(self, **changes: Any) -> None:
        background = self.state.background
        if "kind" in changes:
            kind = changes.pop("kind")
            if kind in BACKGROUND_KINDS:
                background["kind"] = kind
                if kind in ("gradient", "dynamic") and len(background["colors"]) < 2:
                    background["colors"] = [*list(background["colors"]), DEFAULTS["accent"]]
        if "colors" in changes:
            raw = changes.pop("colors") or []
            parsed = [color for color in (normalize_color(item) for item in raw) if color][:3]
            if parsed:
                background["colors"] = parsed
        if "angle" in changes:
            background["angle"] = round(_clamp(changes.pop("angle"), 0, 360, background["angle"]))
        if "image" in changes:
            image = changes.pop("image")
            safe = _safe_relative_path(image if isinstance(image, str) else "")
            background["image"] = safe or ""
        if "style" in changes:
            style = changes.pop("style")
            if style in DYNAMIC_STYLES:
                background["style"] = style
        if "paused" in changes:
            background["paused"] = bool(changes.pop("paused"))
        self.commit(restart=True)

    def set_glass(self, *, enabled: bool | None = None, strength: Any = None) -> None:
        if enabled is not None:
            self.state.glass["enabled"] = bool(enabled)
        if strength is not None:
            self.state.glass["strength"] = round(
                _clamp(strength, 0, 100, self.state.glass["strength"])
            )
        self.commit(restart=False)

    def set_animation(
        self,
        *,
        enabled: bool | None = None,
        speed: Any = None,
        pulse: bool | None = None,
    ) -> None:
        if enabled is not None:
            self.state.animation["enabled"] = bool(enabled)
        if speed is not None:
            self.state.animation["speed"] = round(
                _clamp(speed, 5, 100, self.state.animation["speed"])
            )
        if pulse is not None:
            self.state.animation["pulse"] = bool(pulse)
        self.commit(restart=True)

    def import_background_image(self, filename: str | os.PathLike[str]) -> str:
        """Validate + copy a local image into ``data/images/appearance``.

        Returns the path relative to ``data_dir``.
        """
        source = Path(filename)
        if not source.is_file():
            raise ValueError("Image file not found")
        try:
            size = source.stat().st_size
        except OSError as exc:
            raise ValueError(str(exc)) from exc
        if size > MAX_IMAGE_BYTES:
            raise ValueError("Image is larger than 48 MB")
        if Image is None:
            raise ValueError("Pillow is required for image backgrounds")
        try:
            with Image.open(source) as probe:
                probe.verify()
        except Exception as exc:
            raise ValueError("Unreadable image file") from exc
        extension = source.suffix.lower()
        if extension not in IMAGE_EXTENSIONS:
            extension = ".png"
        content = source.read_bytes()
        digest = hashlib.sha1(content).hexdigest()[:10]
        stem = re.sub(r"[^A-Za-z0-9_-]+", "-", source.stem).strip("-")[:40] or "background"
        target_dir = self.data_dir / "images" / "appearance"
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"{stem}-{digest}{extension}"
        if not target.exists():
            shutil.copyfile(source, target)
        previous = str(self.state.background.get("image") or "")
        relative = target.relative_to(self.data_dir).as_posix()
        self.state.background["image"] = relative
        self.state.background["kind"] = "image"
        self._remove_managed_image(previous, keep=relative)
        self.commit(restart=True)
        return relative

    def clear_background_image(self) -> None:
        previous = str(self.state.background.get("image") or "")
        self.state.background["image"] = ""
        if self.state.background["kind"] == "image":
            self.state.background["kind"] = "gradient"
            if len(self.state.background["colors"]) < 2:
                self.state.background["colors"] = [
                    *list(self.state.background["colors"]),
                    DEFAULTS["accent"],
                ]
        self._remove_managed_image(previous, keep="")
        self.commit(restart=True)

    def _remove_managed_image(self, relative: str, *, keep: str) -> None:
        safe = _safe_relative_path(relative)
        if not safe or safe == keep or not safe.startswith("images/appearance/"):
            return
        candidate = self.data_dir / safe
        with contextlib.suppress(OSError):
            candidate.unlink()
