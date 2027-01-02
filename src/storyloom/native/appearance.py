"""Native Appearance page: presets, background, frosted glass, and per-token colours."""

from __future__ import annotations

import contextlib
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk
from typing import Any

from .theme import (
    BACKGROUND_KINDS,
    DEFAULTS,
    DYNAMIC_STYLES,
    PRESETS,
    TOKEN_GROUPS,
    AppearanceState,
    ThemeManager,
    aurora_frame,
    cover_image,
    flow_frame,
    gradient_image,
    hex_to_rgb,
    mix,
    normalize_color,
    stars_frame,
)
from .widgets import COLORS, Card, Page, ScrollableFrame, section_title

try:
    from PIL import Image, ImageDraw, ImageTk
except Exception:  # pragma: no cover - only without the desktop extra
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    ImageTk = None  # type: ignore[assignment]


def _rgba(color: str, alpha: int) -> tuple[int, int, int, int]:
    return (*hex_to_rgb(color), alpha)


def _swatch(parent: tk.Misc, color: str, command: Any, *, width: int = 3) -> tk.Button:
    """Small colour chip that opens the system colour picker."""
    return tk.Button(
        parent,
        width=width,
        height=1,
        background=color,
        activebackground=color,
        relief="solid",
        borderwidth=1,
        highlightthickness=1,
        highlightbackground=COLORS["line_strong"],
        highlightcolor=COLORS["accent"],
        cursor="hand2",
        padx=0,
        pady=3,
        takefocus=False,
        command=command,
    )


def render_preview(state: AppearanceState, manager: ThemeManager, size: tuple[int, int]) -> Any:
    """Compose a miniature of the app (wallpaper + sidebar + glass card) for ``size``."""
    if Image is None or ImageDraw is None:
        return None
    width, height = max(2, int(size[0])), max(2, int(size[1]))
    background = state.background
    colors = state.background_colors()
    kind = state.background_kind()
    angle = float(background.get("angle", 135))
    image = None
    if kind == "solid":
        image = Image.new("RGB", (width, height), colors[0])
    elif kind == "gradient":
        image = gradient_image((width, height), colors, angle)
    elif kind == "image":
        path = manager.resolve_image(str(background.get("image") or ""))
        image = cover_image(path, (width, height)) if path is not None else None
        if image is None:
            image = gradient_image((width, height), colors, angle)
    else:
        style = str(background.get("style", "aurora"))
        if style == "flow":
            image = flow_frame((width, height), colors, 0.9, None, angle or 120.0)
        elif style == "stars":
            image = stars_frame((width, height), colors, 1.2, None, angle)
        else:
            image = aurora_frame((width, height), colors, 0.8, angle or 145.0)
    palette = manager.palette
    if image is None:
        image = Image.new("RGB", (width, height), palette["background"])
    image = image.convert("RGB")
    draw = ImageDraw.Draw(image, "RGBA")

    margin = max(7, int(height * 0.07))
    gap = max(6, int(width * 0.012))
    sidebar_width = max(64, int(width * 0.19))
    radius = max(6, int(height * 0.07))
    sidebar_box = (margin, margin, margin + sidebar_width, height - margin)
    draw.rounded_rectangle(
        sidebar_box,
        radius=radius,
        fill=_rgba(palette["sidebar"], 255),
        outline=_rgba(palette["sidebar_line"], 255),
    )
    dot = max(6, int(height * 0.05))
    draw.ellipse(
        (margin + 10, margin + 9, margin + 10 + dot, margin + 9 + dot),
        fill=_rgba(palette["accent"], 255),
    )
    row_height = max(12, int(height * 0.085))
    for row in range(6):
        top = margin + int(height * 0.15) + row * int(height * 0.105)
        if top + row_height > height - margin - 4:
            break
        if row == 1:
            draw.rounded_rectangle(
                (margin + 6, top - 2, margin + sidebar_width - 6, top + row_height - 2),
                radius=4,
                fill=_rgba(palette["sidebar_active"], 255),
            )
            foreground = palette["sidebar_active_text"]
            marker = palette["accent_soft"]
        else:
            foreground = palette["sidebar_text"] if row % 2 else palette["sidebar_muted"]
            marker = palette["sidebar_muted"]
        draw.ellipse((margin + 14, top + 4, margin + 18, top + 8), fill=_rgba(marker, 255))
        line_end = margin + 26 + max(16, int((sidebar_width - 48) * (1.0 - row * 0.1)))
        draw.rounded_rectangle(
            (margin + 24, top + 4, min(line_end, margin + sidebar_width - 12), top + 8),
            radius=2,
            fill=_rgba(foreground, 255),
        )

    left = margin + sidebar_width + gap
    card = (left, margin, width - margin, height - margin)
    draw.rounded_rectangle(
        card,
        radius=radius,
        fill=_rgba(palette["surface"], 255),
        outline=_rgba(palette["line"], 255),
    )
    if state.glass["enabled"]:
        # A faint highlight streak sells the "frosted pane" look in the miniature.
        draw.rounded_rectangle(card, radius=radius, fill=_rgba(palette["on_accent"], 18))
        draw.rounded_rectangle(
            (left + 1, margin + 1, width - margin - 1, height - margin - 1),
            radius=max(2, radius - 1),
            outline=_rgba(palette["on_accent"], 40),
        )
    inner_left = left + max(12, int(width * 0.022))
    inner_top = margin + max(10, int(height * 0.085))
    body_width = width - margin - inner_left
    draw.rounded_rectangle(
        (inner_left, inner_top, inner_left + max(14, int(width * 0.035)), inner_top + 4),
        radius=2,
        fill=_rgba(palette["accent"], 255),
    )
    draw.rounded_rectangle(
        (
            inner_left + max(22, int(width * 0.048)),
            inner_top - 4,
            inner_left + max(22, int(width * 0.048)) + int(body_width * 0.42),
            inner_top + 7,
        ),
        radius=3,
        fill=_rgba(palette["ink"], 255),
    )
    line_y = inner_top + int(height * 0.16)
    draw.rounded_rectangle(
        (inner_left, line_y, inner_left + int(body_width * 0.78), line_y + 5),
        radius=2,
        fill=_rgba(palette["muted"], 255),
    )
    line_y += int(height * 0.09)
    draw.rounded_rectangle(
        (inner_left, line_y, inner_left + int(body_width * 0.55), line_y + 5),
        radius=2,
        fill=_rgba(palette["subtle"], 255),
    )
    button_top = inner_top + int(height * 0.42)
    button_height = max(18, int(height * 0.14))
    button_width = max(48, int(width * 0.085))
    draw.rounded_rectangle(
        (inner_left, button_top, inner_left + button_width, button_top + button_height),
        radius=max(4, int(height * 0.035)),
        fill=_rgba(palette["accent"], 255),
    )
    middle = button_top + button_height // 2
    draw.rounded_rectangle(
        (inner_left + 6, middle - 2, inner_left + button_width - 8, middle + 2),
        radius=2,
        fill=_rgba(palette["on_accent"], 255),
    )
    pill_left = inner_left + button_width + 12
    pill_right = pill_left + max(44, int(width * 0.06))
    draw.rounded_rectangle(
        (pill_left, button_top, pill_right, button_top + button_height),
        radius=max(4, int(height * 0.035)),
        fill=_rgba(palette["accent_soft"], 255),
        outline=_rgba(palette["accent_ink"], 255),
    )
    return image


class AppearancePage(Page):
    """Customise presets, wallpaper, frosted glass and every colour token live."""

    def _build(self) -> None:
        self.manager: ThemeManager = self.app.theme
        self._updating = False
        self._closed_page = False
        self._rows: dict[str, dict[str, Any]] = {}
        self._bg_rows: list[dict[str, Any]] = []
        self._preset_buttons: dict[str, ttk.Button] = {}
        self._preview_job: str | None = None
        self._preview_photo: Any = None
        self._preview_item: int | None = None
        self._style_labels = {
            self.t(f"appearance.bg.style.{style}"): style for style in DYNAMIC_STYLES
        }

        self.heading(self.t("nav.appearance"), self.t("appearance.subtitle"))
        self.scroll = ScrollableFrame(self)
        self.scroll.pack(fill="both", expand=True)
        self.form = self.scroll.inner
        self.form.columnconfigure(0, weight=1)

        self._build_presets()
        self._build_preview()
        self._build_background()
        self._build_glass()
        self._build_colors()

        self.manager.add_listener(self._on_theme_changed)
        self._refresh_all()

    # -- layout ---------------------------------------------------------------
    def _card(self) -> tk.Frame:
        card = Card(self.form, padding=18)
        card.pack(fill="x", pady=(0, 12))
        return card.body

    def _build_presets(self) -> None:
        body = self._card()
        header = tk.Frame(body, background=COLORS["surface"])
        header.pack(fill="x", pady=(0, 4))
        section_title(header, self.t("appearance.presets")).pack(side="left")
        self.status_label = ttk.Label(header, text="", style="CardMuted.TLabel")
        self.status_label.pack(side="right")
        ttk.Label(
            body, text=self.t("appearance.presetHint"), style="CardMuted.TLabel", wraplength=900
        ).pack(anchor="w", pady=(0, 8))
        grid = tk.Frame(body, background=COLORS["surface"])
        grid.pack(fill="x")
        for column in range(3):
            grid.columnconfigure(column, weight=1, uniform="presets")
        for index, key in enumerate(PRESETS):
            button = ttk.Button(
                grid,
                text=self.t(PRESETS[key]["label_key"]),
                command=lambda selected=key: self._select_preset(selected),
            )
            button.grid(
                row=index // 3,
                column=index % 3,
                sticky="ew",
                padx=(0 if index % 3 == 0 else 6, 0),
                pady=3,
            )
            self._preset_buttons[key] = button
        footer = tk.Frame(body, background=COLORS["surface"])
        footer.pack(fill="x", pady=(8, 0))
        ttk.Button(
            footer,
            text=self.t("appearance.resetDefault"),
            style="Danger.TButton",
            command=self._reset,
        ).pack(side="left")
        self.saved_label = ttk.Label(footer, text="", style="CardMuted.TLabel")
        self.saved_label.pack(side="left", padx=(10, 0))

    def _build_preview(self) -> None:
        body = self._card()
        section_title(body, self.t("appearance.preview")).pack(anchor="w", pady=(0, 8))
        holder = tk.Frame(body, background=COLORS["surface"], height=190)
        holder.pack(fill="x")
        holder.pack_propagate(False)
        self.preview = tk.Canvas(
            holder,
            height=190,
            highlightthickness=0,
            bd=0,
            background=COLORS["surface"],
        )
        self.preview.pack(fill="both", expand=True)
        self.preview._theme_managed = True
        self.preview.bind("<Configure>", self._on_preview_configure)
        ttk.Label(
            body, text=self.t("appearance.previewHint"), style="CardMuted.TLabel", wraplength=900
        ).pack(anchor="w", pady=(6, 0))

    def _build_background(self) -> None:
        body = self._card()
        section_title(body, self.t("appearance.section.background")).pack(anchor="w", pady=(0, 4))
        ttk.Label(
            body,
            text=self.t("appearance.backgroundHint"),
            style="CardMuted.TLabel",
            wraplength=900,
        ).pack(anchor="w", pady=(0, 8))

        kinds_row = tk.Frame(body, background=COLORS["surface"])
        kinds_row.pack(fill="x")
        self.bg_kind = tk.StringVar(value="solid")
        for kind in BACKGROUND_KINDS:
            ttk.Radiobutton(
                kinds_row,
                text=self.t(f"appearance.bg.{kind}"),
                value=kind,
                variable=self.bg_kind,
                style="Card.TRadiobutton",
                command=self._on_kind,
            ).pack(side="left", padx=(0, 14))

        colors_grid = tk.Frame(body, background=COLORS["surface"])
        colors_grid.pack(fill="x", pady=(10, 0))
        colors_grid.columnconfigure(1, weight=1)
        for index, key in enumerate(("primary", "secondary", "third")):
            ttk.Label(
                colors_grid, text=self.t(f"appearance.bg.{key}"), style="CardLabel.TLabel"
            ).grid(row=index, column=0, sticky="w", padx=(0, 12), pady=4)
            cell = tk.Frame(colors_grid, background=COLORS["surface"])
            cell.grid(row=index, column=1, sticky="w", pady=4)
            swatch = _swatch(cell, "#ffffff", lambda selected=index: self._pick_bg_color(selected))
            swatch.pack(side="left")
            entry = ttk.Entry(cell, width=10)
            entry.pack(side="left", padx=(8, 0))
            entry.bind("<Return>", lambda _event, selected=index: self._apply_bg_entry(selected))
            entry.bind("<FocusOut>", lambda _event, selected=index: self._apply_bg_entry(selected))
            self._bg_rows.append({"swatch": swatch, "entry": entry})
            if index == 2:
                self.bg_third = tk.BooleanVar(value=False)
                ttk.Checkbutton(
                    cell,
                    text=self.t("appearance.bg.useThird"),
                    variable=self.bg_third,
                    style="Card.TCheckbutton",
                    command=self._on_third,
                ).pack(side="left", padx=(12, 0))

        angle_row = tk.Frame(body, background=COLORS["surface"])
        angle_row.pack(fill="x", pady=(8, 0))
        ttk.Label(angle_row, text=self.t("appearance.bg.angle"), style="CardLabel.TLabel").pack(
            side="left", padx=(0, 12)
        )
        self.angle_var = tk.DoubleVar(value=135.0)
        self.angle_scale = ttk.Scale(
            angle_row, from_=0, to=360, variable=self.angle_var, command=self._on_angle
        )
        self.angle_scale.pack(side="left", fill="x", expand=True)
        self.angle_value = ttk.Label(angle_row, text="135°", style="CardMuted.TLabel", width=5)
        self.angle_value.pack(side="left", padx=(8, 0))

        self.image_frame = tk.Frame(body, background=COLORS["surface"])
        ttk.Button(
            self.image_frame,
            text=self.t("appearance.bg.pickImage"),
            command=self._pick_image,
        ).pack(side="left")
        self.image_label = ttk.Label(
            self.image_frame, text="", style="CardMuted.TLabel", wraplength=420
        )
        self.image_label.pack(side="left", padx=(10, 6))
        ttk.Button(
            self.image_frame,
            text=self.t("appearance.bg.clearImage"),
            style="Ghost.TButton",
            command=self._clear_image,
        ).pack(side="left")
        self.image_hint = ttk.Label(
            body, text=self.t("appearance.bg.imageHint"), style="CardMuted.TLabel", wraplength=900
        )

        self.dynamic_frame = tk.Frame(body, background=COLORS["surface"])
        dynamic_row = tk.Frame(self.dynamic_frame, background=COLORS["surface"])
        dynamic_row.pack(fill="x")
        ttk.Label(
            dynamic_row, text=self.t("appearance.bg.dynamicStyle"), style="CardLabel.TLabel"
        ).pack(side="left", padx=(0, 12))
        self.bg_style = ttk.Combobox(
            dynamic_row, state="readonly", values=list(self._style_labels), width=18
        )
        self.bg_style.pack(side="left")
        self.bg_style.bind("<<ComboboxSelected>>", self._on_style)
        self.pause_button = ttk.Button(
            dynamic_row, text=self.t("appearance.bg.pause"), command=self._toggle_pause
        )
        self.pause_button.pack(side="left", padx=(12, 0))
        speed_row = tk.Frame(self.dynamic_frame, background=COLORS["surface"])
        speed_row.pack(fill="x", pady=(8, 0))
        ttk.Label(speed_row, text=self.t("appearance.bg.speed"), style="CardLabel.TLabel").pack(
            side="left", padx=(0, 12)
        )
        self.speed_var = tk.DoubleVar(value=40.0)
        self.speed_scale = ttk.Scale(
            speed_row, from_=5, to=100, variable=self.speed_var, command=self._on_speed
        )
        self.speed_scale.pack(side="left", fill="x", expand=True)
        self.speed_value = ttk.Label(speed_row, text="40%", style="CardMuted.TLabel", width=5)
        self.speed_value.pack(side="left", padx=(8, 0))
        self.dynamic_hint = ttk.Label(
            self.dynamic_frame,
            text=self.t("appearance.bg.dynamicHint"),
            style="CardMuted.TLabel",
            wraplength=900,
        )
        self.dynamic_hint.pack(anchor="w", pady=(6, 0))

    def _build_glass(self) -> None:
        body = self._card()
        header = tk.Frame(body, background=COLORS["surface"])
        header.pack(fill="x", pady=(0, 4))
        section_title(header, self.t("appearance.section.glass")).pack(side="left")
        self.glass_toggle = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            header,
            text=self.t("appearance.glass.enable"),
            variable=self.glass_toggle,
            style="Card.TCheckbutton",
            command=self._on_glass_toggle,
        ).pack(side="right")
        ttk.Label(
            body, text=self.t("appearance.glass.hint"), style="CardMuted.TLabel", wraplength=900
        ).pack(anchor="w", pady=(0, 8))
        row = tk.Frame(body, background=COLORS["surface"])
        row.pack(fill="x")
        ttk.Label(row, text=self.t("appearance.glass.strength"), style="CardLabel.TLabel").pack(
            side="left", padx=(0, 12)
        )
        self.glass_var = tk.DoubleVar(value=55.0)
        self.glass_scale = ttk.Scale(
            row, from_=0, to=100, variable=self.glass_var, command=self._on_glass_scale
        )
        self.glass_scale.pack(side="left", fill="x", expand=True)
        self.glass_value = ttk.Label(row, text="55%", style="CardMuted.TLabel", width=5)
        self.glass_value.pack(side="left", padx=(8, 0))

    def _build_colors(self) -> None:
        body = self._card()
        section_title(body, self.t("appearance.section.colors")).pack(anchor="w", pady=(0, 4))
        ttk.Label(
            body, text=self.t("appearance.colors.hint"), style="CardMuted.TLabel", wraplength=900
        ).pack(anchor="w", pady=(0, 4))
        for group, tokens in TOKEN_GROUPS:
            ttk.Label(
                body, text=self.t(f"appearance.group.{group}"), style="CardLabel.TLabel"
            ).pack(anchor="w", pady=(8, 4))
            grid = tk.Frame(body, background=COLORS["surface"])
            grid.pack(fill="x")
            grid.columnconfigure(0, weight=1, uniform="tokens")
            grid.columnconfigure(1, weight=1, uniform="tokens")
            for index, token in enumerate(tokens):
                cell = tk.Frame(grid, background=COLORS["surface"])
                cell.grid(
                    row=index // 2,
                    column=index % 2,
                    sticky="ew",
                    padx=(0, 10 if index % 2 == 0 else 0),
                    pady=3,
                )
                ttk.Label(
                    cell, text=self.t(f"appearance.token.{token}"), style="CardMuted.TLabel"
                ).pack(side="left", fill="x", expand=True)
                swatch = _swatch(
                    cell,
                    "#ffffff",
                    lambda selected=token: self._pick_token_color(selected),
                    width=2,
                )
                swatch.pack(side="left", padx=(6, 4))
                entry = ttk.Entry(cell, width=9)
                entry.pack(side="left")
                entry.bind(
                    "<Return>", lambda _event, selected=token: self._apply_token_entry(selected)
                )
                entry.bind(
                    "<FocusOut>",
                    lambda _event, selected=token: self._apply_token_entry(selected),
                )
                reset = ttk.Button(
                    cell,
                    text=self.t("appearance.colors.reset"),
                    style="Ghost.TButton",
                    width=4,
                    command=lambda selected=token: self._reset_token(selected),
                )
                reset.pack(side="left", padx=(2, 0))
                self._rows[token] = {"swatch": swatch, "entry": entry, "reset": reset}

    # -- refresh ---------------------------------------------------------------
    def _on_theme_changed(self) -> None:
        if self._closed_page:
            return
        self._refresh_all()

    def on_show(self) -> None:
        self._refresh_all()

    def _refresh_all(self) -> None:
        if self._closed_page:
            return
        state = self.manager.state
        self._updating = True
        try:
            self._refresh_status(state)
            self._refresh_background(state)
            self._refresh_glass(state)
            self._refresh_tokens(state)
        finally:
            self._updating = False
        self._schedule_preview()

    def _refresh_status(self, state: AppearanceState) -> None:
        preset = PRESETS.get(state.preset, PRESETS["default"])
        label = self.t(preset["label_key"])
        if state.is_custom():
            self.status_label.configure(text=self.t("appearance.statusCustom").format(preset=label))
        else:
            self.status_label.configure(text=self.t("appearance.statusPreset").format(preset=label))
        self.saved_label.configure(text=self.t("appearance.autoSaved"))
        for key, button in self._preset_buttons.items():
            button.configure(style="Accent.TButton" if key == state.preset else "TButton")

    def _secondary_fallback(self, primary: str | None = None) -> str:
        first = primary or self.manager.state.background_colors()[0]
        return mix(first, DEFAULTS["accent"], 0.55)

    def _third_fallback(self, colors: list[str]) -> str:
        first = colors[0]
        second = colors[1] if len(colors) > 1 else self._secondary_fallback(first)
        return mix(first, second, 0.5)

    def _refresh_background(self, state: AppearanceState) -> None:
        background = state.background
        kind = state.background_kind()
        colors = state.background_colors()
        self.bg_kind.set(kind)
        for index, row in enumerate(self._bg_rows):
            if index == 0:
                color = colors[0]
            elif index == 1:
                color = colors[1] if len(colors) > 1 else self._secondary_fallback(colors[0])
            else:
                color = colors[2] if len(colors) > 2 else self._third_fallback(colors)
            row["swatch"].configure(background=color, activebackground=color)
            row["entry"].delete(0, "end")
            row["entry"].insert(0, color)
            enabled = True
            if index == 1 and kind == "solid":
                enabled = False
            if index == 2:
                enabled = kind != "solid" and len(colors) > 2
                self.bg_third.set(enabled)
            for widget in (row["entry"], row["swatch"]):
                if enabled:
                    if isinstance(widget, ttk.Widget):
                        widget.state(["!disabled"])
                    else:
                        widget.configure(state="normal")
                elif isinstance(widget, ttk.Widget):
                    widget.state(["disabled"])
                else:
                    widget.configure(state="disabled")
        self.angle_var.set(float(background.get("angle", 135)))
        self.angle_value.configure(text=f"{round(float(background.get('angle', 135)))}°")
        self.bg_style.set(self.t(f"appearance.bg.style.{background.get('style', 'aurora')}"))
        speed = round(float(state.animation.get("speed", 40)))
        self.speed_var.set(float(speed))
        self.speed_value.configure(text=f"{speed}%")
        paused = bool(background.get("paused")) or not bool(state.animation.get("enabled"))
        self.pause_button.configure(
            text=self.t("appearance.bg.play") if paused else self.t("appearance.bg.pause")
        )
        image = str(background.get("image") or "")
        if image:
            resolved = self.manager.resolve_image(image)
            missing = self.t("appearance.bg.imageMissing")
            self.image_label.configure(text=Path(image).name if resolved is not None else missing)
        else:
            self.image_label.configure(text=self.t("appearance.bg.noImage"))

        for frame in (self.image_frame, self.image_hint, self.dynamic_frame):
            frame.pack_forget()
        if kind == "image":
            self.image_frame.pack(fill="x", pady=(8, 0))
            self.image_hint.pack(anchor="w", pady=(4, 0))
        if kind == "dynamic":
            self.dynamic_frame.pack(fill="x", pady=(8, 0))

    def _refresh_glass(self, state: AppearanceState) -> None:
        self.glass_toggle.set(bool(state.glass["enabled"]))
        strength = round(float(state.glass["strength"]))
        self.glass_var.set(float(strength))
        self.glass_value.configure(text=f"{strength}%")

    def _refresh_tokens(self, state: AppearanceState) -> None:
        palette = self.manager.palette
        for token, row in self._rows.items():
            color = palette.get(token, DEFAULTS[token])
            row["swatch"].configure(background=color, activebackground=color)
            row["entry"].delete(0, "end")
            row["entry"].insert(0, color)
            if token in state.palette:
                row["reset"].state(["!disabled"])
            else:
                row["reset"].state(["disabled"])

    # -- actions: presets ------------------------------------------------------
    def _select_preset(self, key: str) -> None:
        if self._updating:
            return
        self.manager.select_preset(key)

    def _reset(self) -> None:
        if self._updating:
            return
        self.manager.reset()

    # -- actions: background ---------------------------------------------------
    def _set_bg_color(self, index: int, color: str) -> None:
        state = self.manager.state
        kind = state.background_kind()
        colors = list(state.background_colors())
        if kind == "solid":
            colors = [color if index == 0 else colors[0]]
            self.manager.set_background(colors=colors)
            return
        had_third = len(colors) > 2
        while len(colors) < 2:
            colors.append(self._secondary_fallback(colors[0]))
        while len(colors) < 3:
            colors.append(self._third_fallback(colors))
        colors[index] = color
        colors = colors[:3] if (index == 2 or had_third) else colors[:2]
        self.manager.set_background(colors=colors)

    def _pick_bg_color(self, index: int) -> None:
        row = self._bg_rows[index]
        try:
            current = str(row["swatch"].cget("background"))
        except tk.TclError:
            current = "#ffffff"
        chosen = colorchooser.askcolor(
            color=current,
            parent=self,
            title=self.t(f"appearance.bg.{('primary', 'secondary', 'third')[index]}"),
        )
        if not chosen or not chosen[1]:
            return
        color = normalize_color(chosen[1])
        if color is not None:
            self._set_bg_color(index, color)

    def _apply_bg_entry(self, index: int) -> None:
        if self._updating:
            return
        state = self.manager.state
        row = self._bg_rows[index]
        raw = row["entry"].get().strip()
        color = normalize_color(raw)
        if color is None:
            self._refresh_all()
            self.app.set_status(self.t("appearance.colors.invalid"))
            return
        if index == 2 and not self.bg_third.get():
            self._refresh_all()
            return
        if index == 1 and state.background_kind() == "solid":
            self._refresh_all()
            return
        self._set_bg_color(index, color)

    def _on_kind(self) -> None:
        if self._updating:
            return
        self.manager.set_background(kind=self.bg_kind.get())

    def _on_third(self) -> None:
        if self._updating:
            return
        state = self.manager.state
        colors = list(state.background_colors())
        if self.bg_third.get():
            while len(colors) < 2:
                colors.append(self._secondary_fallback(colors[0]))
            if len(colors) < 3:
                colors.append(self._third_fallback(colors))
            colors = colors[:3]
        else:
            colors = colors[:2]
        self.manager.set_background(colors=colors)

    def _on_angle(self, value: str) -> None:
        if self._updating:
            return
        with contextlib.suppress(TypeError, ValueError):
            angle = round(float(value))
            self.angle_value.configure(text=f"{angle}°")
            self.manager.state.background["angle"] = angle
            self.manager.request_apply(restart=True)

    def _on_style(self, _event: tk.Event | None = None) -> None:
        if self._updating:
            return
        style = self._style_labels.get(self.bg_style.get())
        if style:
            self.manager.set_background(style=style)

    def _on_speed(self, value: str) -> None:
        if self._updating:
            return
        with contextlib.suppress(TypeError, ValueError):
            speed = round(float(value))
            self.speed_value.configure(text=f"{speed}%")
            self.manager.state.animation["speed"] = max(5, min(100, speed))
            self.manager.request_apply(restart=True)

    def _toggle_pause(self) -> None:
        state = self.manager.state
        if state.background.get("paused") or not state.animation.get("enabled"):
            if not state.animation.get("enabled"):
                state.animation["enabled"] = True
            self.manager.set_background(paused=False)
        else:
            self.manager.set_background(paused=True)

    def _pick_image(self) -> None:
        filename = filedialog.askopenfilename(
            parent=self,
            title=self.t("appearance.bg.pickImage"),
            filetypes=[
                (self.t("appearance.bg.imageFilter"), "*.png *.jpg *.jpeg *.webp *.bmp"),
                ("All files", "*.*"),
            ],
        )
        if not filename:
            return
        try:
            self.manager.import_background_image(filename)
        except ValueError as exc:
            messagebox.showwarning(
                self.t("appearance.bg.pickImage"),
                self.t("appearance.bg.imageFailed").format(detail=str(exc)),
                parent=self,
            )
            return

    def _clear_image(self) -> None:
        self.manager.clear_background_image()

    # -- actions: glass --------------------------------------------------------
    def _on_glass_toggle(self) -> None:
        if self._updating:
            return
        self.manager.set_glass(enabled=bool(self.glass_toggle.get()))

    def _on_glass_scale(self, value: str) -> None:
        if self._updating:
            return
        with contextlib.suppress(TypeError, ValueError):
            strength = round(float(value))
            self.glass_value.configure(text=f"{strength}%")
            self.manager.state.glass["strength"] = max(0, min(100, strength))
            self.manager.request_apply(restart=False)

    # -- actions: token colours ------------------------------------------------
    def _pick_token_color(self, token: str) -> None:
        current = self.manager.palette.get(token, DEFAULTS[token])
        chosen = colorchooser.askcolor(
            color=current, parent=self, title=self.t(f"appearance.token.{token}")
        )
        if not chosen or not chosen[1]:
            return
        color = normalize_color(chosen[1])
        if color is None:
            return
        with contextlib.suppress(KeyError, ValueError):
            self.manager.set_color(token, color)

    def _apply_token_entry(self, token: str) -> None:
        if self._updating or self._closed_page:
            return
        row = self._rows.get(token)
        if row is None:
            return
        raw = row["entry"].get().strip()
        color = normalize_color(raw)
        if color is None:
            self._refresh_token_row(token)
            self.app.set_status(self.t("appearance.colors.invalid"))
            return
        try:
            self.manager.set_color(token, color)
        except (KeyError, ValueError):
            self._refresh_token_row(token)

    def _refresh_token_row(self, token: str) -> None:
        row = self._rows.get(token)
        if row is None:
            return
        color = self.manager.palette.get(token, DEFAULTS[token])
        row["entry"].delete(0, "end")
        row["entry"].insert(0, color)

    def _reset_token(self, token: str) -> None:
        if self._updating:
            return
        with contextlib.suppress(KeyError):
            self.manager.reset_color(token)

    # -- preview ---------------------------------------------------------------
    def _on_preview_configure(self, _event: tk.Event) -> None:
        self._schedule_preview()

    def _schedule_preview(self, delay: int = 120) -> None:
        if self._closed_page:
            return
        if self._preview_job is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(self._preview_job)
            self._preview_job = None
        with contextlib.suppress(tk.TclError):
            self._preview_job = self.after(delay, self._draw_preview)

    def _draw_preview(self) -> None:
        self._preview_job = None
        if self._closed_page:
            return
        canvas = self.preview
        try:
            width, height = canvas.winfo_width(), canvas.winfo_height()
        except tk.TclError:
            return
        if width < 40 or height < 30:
            return
        if Image is None or ImageTk is None or ImageDraw is None:
            with contextlib.suppress(tk.TclError):
                canvas.configure(background=self.manager.palette["background"])
            return
        try:
            image = render_preview(self.manager.state, self.manager, (width, height))
            if image is None:
                return
            photo = ImageTk.PhotoImage(image)
            if self._preview_item is None:
                self._preview_item = canvas.create_image(0, 0, anchor="nw", image=photo)
            else:
                canvas.itemconfigure(self._preview_item, image=photo)
            canvas.configure(background=self.manager.palette["background"])
        except (tk.TclError, ValueError):
            return
        self._preview_photo = photo

    # -- lifecycle -------------------------------------------------------------
    def close(self) -> None:
        self._closed_page = True
        if self._preview_job is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(self._preview_job)
            self._preview_job = None
        self.manager.remove_listener(self._on_theme_changed)
        super().close()
