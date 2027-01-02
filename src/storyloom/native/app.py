"""StoryLoom's native Tk application shell."""

from __future__ import annotations

import contextlib
import ctypes
import sys
import time
import tkinter as tk
from collections.abc import Callable
from tkinter import messagebox, ttk
from typing import ClassVar

from storyloom import __version__
from storyloom.config import StoryConfig

from .agent import AgentPage
from .appearance import AppearancePage
from .articles import ArticlesPage
from .characters import CharactersPage
from .i18n import language_name, translate
from .images import ImagesPage
from .localimage import LocalImagePage
from .lofter import LofterPage
from .mobile import MobileSyncPage
from .prompts import PromptsPage
from .relations import RelationsPage
from .runtime import NativeRuntime
from .settings import SettingsPage
from .styles import StylesPage
from .theme import ThemeManager
from .widgets import COLORS, FONT_FAMILY, NAV_ITEMS, NavButton, Page, round_rect
from .writing import WritingPage


class _PageRegistry(dict):
    """Build each page the first time it is used; startup only builds the visible page."""

    def __init__(self, factory: Callable[[str], Page]):
        super().__init__()
        self._factory = factory

    def __missing__(self, key: str) -> Page:
        page = self._factory(key)
        self[key] = page
        return page


def create_tk_root() -> tk.Tk:
    """Create a Tk root, retrying when the bundled Tcl runtime fails to initialise."""
    last: tk.TclError | None = None
    for _attempt in range(5):
        try:
            return tk.Tk()
        except tk.TclError as exc:
            last = exc
            time.sleep(0.05)
    assert last is not None
    raise last


class NativeApplication:
    """Native desktop application; owns no browser or HTTP server."""

    PAGE_CLASSES: ClassVar[dict[str, type[Page]]] = {
        "articles": ArticlesPage,
        "writing": WritingPage,
        "agent": AgentPage,
        "characters": CharactersPage,
        "relations": RelationsPage,
        "prompts": PromptsPage,
        "styles": StylesPage,
        "images": ImagesPage,
        "localgen": LocalImagePage,
        "lofter": LofterPage,
        "appearance": AppearancePage,
        "settings": SettingsPage,
        "mobile": MobileSyncPage,
    }
    _AGENT_TOOL_DOMAINS: ClassVar[dict[str, str]] = {
        "create_article": "articles",
        "update_article": "articles",
        "append_to_article": "articles",
        "add_chapter": "articles",
        "update_chapter": "articles",
        "delete_chapter": "articles",
        "create_character": "characters",
        "update_character": "characters",
        "delete_character": "characters",
        "create_relationship": "relations",
        "update_relationship": "relations",
        "delete_relationship": "relations",
        "draft_image_prompts": "prompts",
        "generate_images": "images",
        "inspect_local_image_environment": "localgen",
        "download_local_image_model": "localgen",
        "setup_local_image_backend": "localgen",
        "test_local_image_generation": "images",
    }
    NAV_GROUPS: ClassVar[tuple[tuple[str, tuple[str, ...]], ...]] = (
        ("nav.group.workspace", ("articles", "writing", "agent", "lofter")),
        (
            "nav.group.studio",
            ("characters", "relations", "prompts", "styles", "images", "localgen"),
        ),
        ("nav.group.system", ("appearance", "settings", "mobile")),
    )

    def __init__(self, config: StoryConfig, *, root: tk.Tk | None = None):
        self.runtime = NativeRuntime(config)
        self.detected_image_backend = self.runtime.auto_detect_image_backend()
        self.language = language_name(config.app.language)
        self.root = root or create_tk_root()
        self.root.title("StoryLoom")
        width = min(1360, max(1080, self.root.winfo_screenwidth() - 96))
        height = min(860, max(700, self.root.winfo_screenheight() - 120))
        self.root.geometry(f"{width}x{height}")
        self.root.minsize(1080, 700)
        self.theme = ThemeManager(self)
        self.root.configure(background=COLORS["background"])
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        scaling = 1.0
        with contextlib.suppress(tk.TclError, ValueError):
            scaling = float(self.root.tk.call("tk", "scaling"))
        # 125% Windows scaling already maps to a Tk scaling of 1.67, so switch to the
        # dense sidebar well before the old 1.75 threshold.
        self._compact_navigation = scaling >= 1.5
        self._configure_style()
        # The wallpaper canvas sits on the root behind everything; the shell keeps a
        # margin so the background (and the gap between the glass panels) stays visible.
        self._margin = 8 if self._compact_navigation else 12
        self.shell = tk.Frame(self.root, background=COLORS["background"])
        self.shell.pack(fill="both", expand=True, padx=self._margin, pady=(self._margin, 6))
        self.navigation = tk.Frame(
            self.shell,
            background=COLORS["sidebar"],
            width=228,
            padx=14,
            pady=6 if self._compact_navigation else 12,
            highlightthickness=1,
            highlightbackground=COLORS["sidebar_line"],
            highlightcolor=COLORS["sidebar_line"],
            bd=0,
        )
        self.navigation.pack(side="left", fill="y", padx=(0, 10))
        self.navigation.pack_propagate(False)
        self._glass_frame = tk.Frame(
            self.shell,
            background=COLORS["background"],
            highlightthickness=1,
            highlightbackground=COLORS["line"],
            highlightcolor=COLORS["line"],
            bd=0,
        )
        self._glass_frame.pack(side="left", fill="both", expand=True)
        self.container = ttk.Frame(self._glass_frame, style="Page.TFrame")
        self.container.pack(fill="both", expand=True)
        self.status = tk.StringVar(value=self.t("common.ready"))
        self._status_meta = tk.StringVar(value="")
        self._status_bar = tk.Frame(
            self.root,
            background=COLORS["surface"],
            highlightthickness=1,
            highlightbackground=COLORS["line"],
            highlightcolor=COLORS["line"],
            bd=0,
        )
        self._status_bar.pack(
            fill="x", side="bottom", before=self.shell, padx=self._margin, pady=(0, self._margin)
        )
        tk.Frame(self._status_bar, height=1, background=COLORS["line"]).pack(side="top", fill="x")
        status_row = tk.Frame(self._status_bar, background=COLORS["surface"])
        status_row.pack(side="top", fill="x", padx=18, pady=7)
        self._status_dot = tk.Label(
            status_row,
            text="●",
            background=COLORS["surface"],
            foreground=COLORS["accent"],
            font=(FONT_FAMILY, 7),
        )
        self._status_dot.pack(side="left", padx=(0, 6))
        status = ttk.Label(status_row, textvariable=self.status, style="Status.TLabel")
        status.pack(side="left")
        chip = tk.Frame(
            status_row,
            background=COLORS["surface_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["line"],
            padx=9,
            pady=2,
        )
        chip.pack(side="right")
        meta = ttk.Label(chip, textvariable=self._status_meta, style="Chip.TLabel")
        meta.pack()
        self.nav_buttons: dict[str, tk.Label] = {}
        self.nav_items: dict[str, NavButton] = {}
        self._pending_agent_refresh: set[str] = set()
        self._agent_refresh_job: str | None = None
        self._pending_mobile_refresh: set[str] = set()
        self._mobile_refresh_job: str | None = None
        self.pages: dict[str, Page] = _PageRegistry(self._build_page)
        self.current_page = ""
        self._update_status_meta()
        if self.detected_image_backend:
            self.status.set(self.t("status.imageAuto").format(provider=self.detected_image_backend))
        self._build_navigation()
        self.show_page("articles")
        self._attach_mobile_notify()
        self.root.after(100, self.root.focus_force)
        self._bind_shortcuts()
        self.theme.attach(self)

    def _build_page(self, name: str) -> Page:
        page_class = self.PAGE_CLASSES.get(name)
        if page_class is None:
            raise KeyError(name)
        return page_class(self.container, self)

    def _bind_shortcuts(self) -> None:
        self.root.bind("<Control-s>", self._shortcut_save)
        self.root.bind("<Control-1>", lambda _event: self.show_page("articles"))
        self.root.bind("<Control-2>", lambda _event: self.show_page("writing"))
        self.root.bind("<Control-3>", lambda _event: self.show_page("characters"))
        self.root.bind("<Control-4>", lambda _event: self.show_page("prompts"))
        self.root.bind("<Control-5>", lambda _event: self.show_page("settings"))
        self.root.bind("<Control-6>", lambda _event: self.show_page("relations"))
        self.root.bind("<Control-7>", lambda _event: self.show_page("agent"))

    def _shortcut_save(self, _event: tk.Event | None = None) -> str:
        page = self.pages.get(self.current_page)
        save = getattr(page, "save", None)
        if callable(save):
            save()
        return "break"

    def _configure_style(self) -> None:
        style = ttk.Style(self.root)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        family = FONT_FAMILY
        self.root.option_add("*TCombobox*Listbox.font", (family, 10))
        self.root.option_add("*TCombobox*Listbox.background", COLORS["surface"])
        self.root.option_add("*TCombobox*Listbox.foreground", COLORS["ink"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", COLORS["accent"])
        self.root.option_add("*TCombobox*Listbox.selectForeground", COLORS["on_accent"])
        style.configure(
            ".",
            font=(family, 10),
            background=COLORS["background"],
            foreground=COLORS["ink"],
            bordercolor=COLORS["line"],
            lightcolor=COLORS["surface"],
            darkcolor=COLORS["surface"],
            troughcolor=COLORS["surface_alt"],
            focuscolor=COLORS["accent"],
            selectbackground=COLORS["selection"],
            selectforeground=COLORS["selection_ink"],
        )
        style.configure("Page.TFrame", background=COLORS["background"])
        style.configure("TFrame", background=COLORS["background"])
        style.configure("Card.TFrame", background=COLORS["surface"])
        style.configure("TLabel", background=COLORS["background"], foreground=COLORS["ink"])
        style.configure("Card.TLabel", background=COLORS["surface"], foreground=COLORS["ink"])
        style.configure(
            "Title.TLabel",
            font=(family, 21, "bold"),
            background=COLORS["background"],
            foreground=COLORS["ink"],
        )
        style.configure(
            "Subtitle.TLabel",
            background=COLORS["background"],
            foreground=COLORS["muted"],
            font=(family, 9),
        )
        style.configure(
            "Eyebrow.TLabel",
            background=COLORS["background"],
            foreground=COLORS["accent_ink"],
            font=(family, 8, "bold"),
        )
        style.configure(
            "Pill.TLabel",
            background=COLORS["accent_soft"],
            foreground=COLORS["accent_ink"],
            font=(family, 9, "bold"),
        )
        style.configure(
            "CardTitle.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["ink"],
            font=(family, 12, "bold"),
        )
        style.configure(
            "CardMuted.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["muted"],
            font=(family, 9),
        )
        style.configure(
            "CardOk.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["success"],
            font=(family, 9, "bold"),
        )
        style.configure(
            "CardWarn.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["warning"],
            font=(family, 9, "bold"),
        )
        style.configure(
            "CardDanger.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["danger"],
            font=(family, 9, "bold"),
        )
        style.configure(
            "DownloadTitle.TLabel",
            background=COLORS["surface_alt"],
            foreground=COLORS["ink"],
            font=(family, 10, "bold"),
        )
        style.configure(
            "DownloadMuted.TLabel",
            background=COLORS["surface_alt"],
            foreground=COLORS["muted"],
            font=(family, 9),
        )
        style.configure(
            "CardLabel.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["ink"],
            font=(family, 10, "bold"),
        )
        style.configure(
            "FieldLabel.TLabel",
            background=COLORS["background"],
            foreground=COLORS["ink"],
            font=(family, 10, "bold"),
        )
        style.configure(
            "Status.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["muted"],
            font=(family, 9),
        )
        style.configure(
            "Chip.TLabel",
            background=COLORS["surface_alt"],
            foreground=COLORS["muted"],
            font=(family, 9),
        )
        style.configure(
            "Ok.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["success"],
            font=(family, 9, "bold"),
        )
        style.configure(
            "Warn.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["warning"],
            font=(family, 9, "bold"),
        )
        style.configure(
            "TButton",
            padding=(15, 9),
            borderwidth=1,
            bordercolor=COLORS["line_strong"],
            lightcolor=COLORS["surface"],
            darkcolor=COLORS["surface"],
            background=COLORS["surface"],
            foreground=COLORS["ink"],
            font=(family, 10),
        )
        style.map(
            "TButton",
            background=[
                ("disabled", COLORS["surface_alt"]),
                ("pressed", COLORS["accent_soft"]),
                ("active", COLORS["surface_alt"]),
            ],
            foreground=[("disabled", COLORS["subtle"])],
            bordercolor=[("focus", COLORS["accent"])],
        )
        style.configure(
            "Accent.TButton",
            background=COLORS["accent"],
            foreground=COLORS["on_accent"],
            bordercolor=COLORS["accent"],
            lightcolor=COLORS["accent"],
            darkcolor=COLORS["accent"],
            borderwidth=0,
            font=(family, 10, "bold"),
            padding=(16, 9),
        )
        style.map(
            "Accent.TButton",
            background=[
                ("disabled", COLORS["accent_disabled"]),
                ("pressed", COLORS["accent_pressed"]),
                ("active", COLORS["accent_hover"]),
            ],
            foreground=[("disabled", COLORS["on_accent_disabled"])],
            bordercolor=[
                ("disabled", COLORS["accent_disabled"]),
                ("pressed", COLORS["accent_pressed"]),
                ("active", COLORS["accent_hover"]),
            ],
            lightcolor=[
                ("pressed", COLORS["accent_pressed"]),
                ("active", COLORS["accent_hover"]),
            ],
            darkcolor=[
                ("pressed", COLORS["accent_pressed"]),
                ("active", COLORS["accent_hover"]),
            ],
        )
        style.configure(
            "Danger.TButton",
            background=COLORS["surface"],
            foreground=COLORS["danger"],
            bordercolor=COLORS["danger_line"],
            lightcolor=COLORS["surface"],
            darkcolor=COLORS["surface"],
        )
        style.map(
            "Danger.TButton",
            background=[
                ("pressed", COLORS["danger_soft"]),
                ("active", COLORS["danger_soft"]),
            ],
            bordercolor=[("active", COLORS["danger_line_active"])],
            foreground=[("disabled", COLORS["subtle"])],
        )
        style.configure(
            "Ghost.TButton",
            background=COLORS["surface"],
            foreground=COLORS["muted"],
            borderwidth=0,
            padding=(9, 5),
            lightcolor=COLORS["surface"],
            darkcolor=COLORS["surface"],
            font=(family, 9),
        )
        style.map(
            "Ghost.TButton",
            background=[("pressed", COLORS["accent_soft"]), ("active", COLORS["accent_soft"])],
            foreground=[("active", COLORS["accent_ink"]), ("disabled", COLORS["subtle"])],
        )
        style.configure(
            "Link.TButton",
            background=COLORS["surface"],
            foreground=COLORS["muted"],
            borderwidth=0,
            padding=(4, 2),
            lightcolor=COLORS["surface"],
            darkcolor=COLORS["surface"],
            font=(family, 9),
        )
        style.map(
            "Link.TButton",
            background=[("pressed", COLORS["accent_soft"]), ("active", COLORS["accent_soft"])],
            foreground=[("active", COLORS["accent_ink"]), ("disabled", COLORS["subtle"])],
        )
        style.configure("Compact.TButton", padding=(7, 4))
        style.configure(
            "TEntry",
            padding=(10, 7),
            borderwidth=1,
            fieldbackground=COLORS["surface"],
            foreground=COLORS["ink"],
            insertcolor=COLORS["ink"],
            selectbackground=COLORS["selection"],
            selectforeground=COLORS["selection_ink"],
            bordercolor=COLORS["line_strong"],
            lightcolor=COLORS["surface"],
            darkcolor=COLORS["surface"],
        )
        style.map(
            "TEntry",
            bordercolor=[("focus", COLORS["accent"])],
            lightcolor=[("focus", COLORS["accent"])],
            darkcolor=[("focus", COLORS["accent"])],
            fieldbackground=[("disabled", COLORS["surface_alt"])],
            foreground=[("disabled", COLORS["subtle"])],
        )
        style.configure(
            "TCombobox",
            padding=(10, 7),
            fieldbackground=COLORS["surface"],
            foreground=COLORS["ink"],
            arrowcolor=COLORS["muted"],
            bordercolor=COLORS["line_strong"],
            lightcolor=COLORS["surface"],
            darkcolor=COLORS["surface"],
            background=COLORS["surface"],
            selectbackground=COLORS["selection"],
            selectforeground=COLORS["selection_ink"],
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", COLORS["surface"]), ("disabled", COLORS["surface_alt"])],
            foreground=[("readonly", COLORS["ink"])],
            bordercolor=[("focus", COLORS["accent"])],
            arrowcolor=[("active", COLORS["ink"])],
            background=[("active", COLORS["surface_alt"])],
        )
        style.configure(
            "TSpinbox",
            padding=(8, 6),
            fieldbackground=COLORS["surface"],
            foreground=COLORS["ink"],
            arrowcolor=COLORS["muted"],
            bordercolor=COLORS["line_strong"],
        )
        style.map(
            "TSpinbox",
            bordercolor=[("focus", COLORS["accent"])],
            arrowcolor=[("active", COLORS["ink"])],
        )
        style.configure(
            "Local.Horizontal.TProgressbar",
            background=COLORS["accent"],
            troughcolor=COLORS["line"],
            bordercolor=COLORS["surface_alt"],
            lightcolor=COLORS["accent"],
            darkcolor=COLORS["accent"],
            thickness=10,
            borderwidth=0,
        )
        style.configure(
            "Treeview",
            rowheight=36,
            font=(family, 10),
            background=COLORS["surface"],
            fieldbackground=COLORS["surface"],
            foreground=COLORS["ink"],
            borderwidth=0,
            relief="flat",
        )
        style.map(
            "Treeview",
            background=[("selected", COLORS["selection"])],
            foreground=[("selected", COLORS["selection_ink"])],
        )
        style.configure(
            "Treeview.Heading",
            background=COLORS["surface_alt"],
            foreground=COLORS["muted"],
            relief="flat",
            font=(family, 9, "bold"),
            padding=(10, 8),
            borderwidth=0,
        )
        style.map("Treeview.Heading", background=[("active", COLORS["surface_alt"])])
        style.configure(
            "TNotebook",
            background=COLORS["surface"],
            borderwidth=0,
            tabmargins=(0, 2, 0, 0),
        )
        style.configure(
            "TNotebook.Tab",
            padding=(17, 9),
            background=COLORS["surface_alt"],
            foreground=COLORS["muted"],
            borderwidth=0,
            font=(family, 10),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", COLORS["surface"]), ("active", COLORS["accent_soft"])],
            foreground=[
                ("selected", COLORS["accent_ink"]),
                ("active", COLORS["accent_ink"]),
            ],
            font=[("selected", (family, 10, "bold"))],
        )
        style.configure(
            "TLabelframe",
            background=COLORS["surface"],
            bordercolor=COLORS["line"],
            lightcolor=COLORS["surface"],
            darkcolor=COLORS["surface"],
        )
        style.configure(
            "TLabelframe.Label",
            background=COLORS["surface"],
            foreground=COLORS["muted"],
            font=(family, 9, "bold"),
        )
        style.configure(
            "TRadiobutton",
            background=COLORS["background"],
            foreground=COLORS["ink"],
            font=(family, 10),
            focuscolor=COLORS["accent"],
        )
        style.map(
            "TRadiobutton",
            background=[("active", COLORS["background"])],
            foreground=[("selected", COLORS["accent_ink"])],
        )
        style.configure(
            "TCheckbutton",
            background=COLORS["background"],
            foreground=COLORS["ink"],
            font=(family, 10),
            focuscolor=COLORS["accent"],
        )
        style.map(
            "TCheckbutton",
            background=[("active", COLORS["background"])],
            foreground=[("selected", COLORS["accent_ink"])],
        )
        style.configure("Card.TRadiobutton", background=COLORS["surface"])
        style.map(
            "Card.TRadiobutton",
            background=[("active", COLORS["surface"])],
            foreground=[("selected", COLORS["accent_ink"])],
        )
        style.configure("Card.TCheckbutton", background=COLORS["surface"])
        style.map(
            "Card.TCheckbutton",
            background=[("active", COLORS["surface"])],
            foreground=[("selected", COLORS["accent_ink"])],
        )
        style.configure("TPanedwindow", background=COLORS["background"])
        style.configure("Sash", sashthickness=8, gripcount=0, background=COLORS["background"])
        for orient in ("Vertical", "Horizontal"):
            scrollbar_style = f"{orient}.TScrollbar"
            style.configure(
                scrollbar_style,
                background=COLORS["line_strong"],
                troughcolor=COLORS["surface"],
                bordercolor=COLORS["surface"],
                lightcolor=COLORS["line_strong"],
                darkcolor=COLORS["line_strong"],
                arrowcolor=COLORS["subtle"],
                arrowsize=12,
                relief="flat",
                borderwidth=0,
                gripcount=0,
                width=12,
            )
            # A slim arrow-free scrollbar: Tk sizes the clam trough from the arrow
            # size, so zeroing the arrows collapsed the whole bar to a few pixels.
            style.layout(
                scrollbar_style,
                [
                    (
                        f"{orient}.Scrollbar.trough",
                        {
                            "sticky": "ns" if orient == "Vertical" else "ew",
                            "children": [
                                (f"{orient}.Scrollbar.thumb", {"unit": 1, "sticky": "nswe"})
                            ],
                        },
                    )
                ],
            )
            style.map(
                scrollbar_style,
                background=[("pressed", COLORS["accent"]), ("active", COLORS["accent_soft"])],
            )

    def _build_navigation(self) -> None:
        compact = self._compact_navigation
        brand = tk.Frame(self.navigation, background=COLORS["sidebar"])
        brand.pack(fill="x", pady=(0, 4) if compact else (0, 8))
        mark_size = 30 if compact else 40
        mark_scale = mark_size / 40.0
        mark = tk.Canvas(
            brand,
            width=mark_size,
            height=mark_size,
            background=COLORS["sidebar"],
            highlightthickness=0,
            bd=0,
        )
        mark.pack(side="left", padx=(0, 6) if compact else (0, 10))
        round_rect(
            mark,
            1,
            1,
            mark_size - 1,
            mark_size - 1,
            9 if compact else 11,
            fill=COLORS["accent"],
            outline="",
        )
        mark.create_text(
            mark_size * 0.5,
            mark_size * 0.375,
            text="✦",
            fill=COLORS["on_accent"],
            font=(FONT_FAMILY, 10 if compact else 13, "bold"),
        )
        mark.create_line(
            8 * mark_scale,
            29 * mark_scale,
            16 * mark_scale,
            26 * mark_scale,
            24 * mark_scale,
            29 * mark_scale,
            32 * mark_scale,
            23 * mark_scale,
            fill=COLORS["gold"],
            width=2 if compact else 3,
            smooth=True,
            capstyle="round",
            joinstyle="round",
        )
        title_frame = tk.Frame(brand, background=COLORS["sidebar"])
        title_frame.pack(side="left", fill="x", expand=True)
        tk.Label(
            title_frame,
            text="StoryLoom",
            background=COLORS["sidebar"],
            foreground=COLORS["sidebar_title"],
            font=(FONT_FAMILY, 14 if compact else 17, "bold"),
            anchor="w",
        ).pack(anchor="w")
        if not compact:
            tk.Label(
                title_frame,
                text=f"v{__version__}",
                background=COLORS["sidebar"],
                foreground=COLORS["gold"],
                font=(FONT_FAMILY, 8, "bold"),
                anchor="w",
            ).pack(anchor="w", pady=(1, 0))
            tk.Label(
                self.navigation,
                text=self.t("app.tagline"),
                background=COLORS["sidebar"],
                foreground=COLORS["sidebar_muted"],
                wraplength=190,
                justify="left",
                font=(FONT_FAMILY, 9),
            ).pack(fill="x", pady=(0, 4), padx=8)
        nav_by_name = {name: (icon, key) for name, icon, key in NAV_ITEMS}
        groups = (
            ((None, tuple(name for name, _icon, _key in NAV_ITEMS)),)
            if compact
            else self.NAV_GROUPS
        )
        for group_key, names in groups:
            if group_key is not None:
                tk.Label(
                    self.navigation,
                    text=self.t(group_key),
                    background=COLORS["sidebar"],
                    foreground=COLORS["sidebar_muted"],
                    font=(FONT_FAMILY, 8, "bold"),
                    anchor="w",
                ).pack(fill="x", padx=10, pady=(6, 2))
            for name in names:
                icon, key = nav_by_name[name]
                button = NavButton(
                    self.navigation,
                    icon,
                    self.t(key),
                    lambda selected=name: self.show_page(selected),
                    pady=0 if compact else 1,
                    compact=compact,
                )
                button.pack(fill="x", pady=1)
                self.nav_items[name] = button
                self.nav_buttons[name] = button.label
        footer = tk.Frame(self.navigation, background=COLORS["sidebar"])
        footer.pack(side="bottom", fill="x", pady=(2, 0) if compact else (4, 0))
        if not compact:
            tk.Frame(footer, height=1, background=COLORS["sidebar_line"]).pack(
                fill="x", pady=(0, 6)
            )
        mode = self.t("common.demo") if self.runtime.config.app.demo_mode else "Local / 本地"
        badge = tk.Frame(
            footer,
            background=COLORS["sidebar_active"],
            padx=8 if compact else 10,
            pady=4 if compact else 6,
            highlightthickness=1,
            highlightbackground=COLORS["sidebar_line"],
        )
        badge.pack(anchor="w")
        tk.Label(
            badge,
            text="●",
            background=COLORS["sidebar_active"],
            foreground=COLORS["sidebar_online"],
            font=(FONT_FAMILY, 7),
        ).pack(side="left", padx=(0, 6))
        tk.Label(
            badge,
            text=mode,
            background=COLORS["sidebar_active"],
            foreground=COLORS["sidebar_text"],
            font=(FONT_FAMILY, 8 if compact else 9),
        ).pack(side="left")

    def t(self, key: str) -> str:
        return translate(key, self.language)

    def show_page(self, name: str) -> None:
        if name == self.current_page:
            return
        if self.current_page:
            previous = self.pages.get(self.current_page)
            if previous is not None:
                flush = getattr(previous, "flush_autosave", None)
                if callable(flush) and not flush():
                    confirm = getattr(previous, "confirm_leave", None)
                    if callable(confirm) and not confirm():
                        return
                previous.pack_forget()
        self.current_page = name
        page = self.pages[name]
        page.pack(fill="both", expand=True)
        self.theme.sync_subtree(page)
        page.on_show()
        for item, button in self.nav_items.items():
            button.set_active(item == name)

    # -- assistant-driven refresh ------------------------------------------------
    def after_agent_tool(self, tool_name: str, ok: bool = True) -> None:
        """Refresh pages affected by a successful assistant tool call (coalesced)."""
        if not ok:
            return
        domain = self._AGENT_TOOL_DOMAINS.get(str(tool_name))
        if not domain:
            return
        self._pending_agent_refresh.add(domain)
        if self._agent_refresh_job is None:
            with contextlib.suppress(tk.TclError):
                self._agent_refresh_job = self.root.after(80, self._flush_agent_refresh)

    def _flush_agent_refresh(self) -> None:
        self._agent_refresh_job = None
        domains = sorted(self._pending_agent_refresh)
        self._pending_agent_refresh.clear()
        for domain in domains:
            self._refresh_domain(domain)

    # -- phone-driven refresh ----------------------------------------------------
    def _attach_mobile_notify(self) -> None:
        """Let the LAN server wake the Tk thread after a phone writes data."""
        mobile = getattr(self.runtime, "mobile_sync", None)
        if mobile is None:
            return
        with contextlib.suppress(Exception):
            mobile.notify = self._on_mobile_change

    def _on_mobile_change(self, domain: str) -> None:
        """Thread-safe callback; called from the uvicorn thread, never touches Tk directly."""
        if getattr(self, "_closed", False):
            return
        with contextlib.suppress(tk.TclError, RuntimeError):
            self.root.after(0, lambda: self._queue_mobile_refresh(str(domain)))

    def _queue_mobile_refresh(self, domain: str) -> None:
        self._pending_mobile_refresh.add(domain)
        if self._mobile_refresh_job is None:
            with contextlib.suppress(tk.TclError):
                self._mobile_refresh_job = self.root.after(160, self._flush_mobile_refresh)

    def _flush_mobile_refresh(self) -> None:
        self._mobile_refresh_job = None
        domains = sorted(self._pending_mobile_refresh)
        self._pending_mobile_refresh.clear()
        with contextlib.suppress(tk.TclError):
            if not self.root.winfo_exists():
                return
        for domain in domains:
            with contextlib.suppress(Exception):
                self._refresh_domain(domain)

    def _refresh_domain(self, domain: str) -> None:
        if domain == "articles":
            page = self.pages.get("articles")
            if page is not None:
                page.refresh_list()
                reload_current = getattr(page, "reload_if_clean", None)
                if callable(reload_current):
                    reload_current()
        elif domain == "characters":
            page = self.pages.get("characters")
            if page is not None:
                page.refresh_list()
                reload_current = getattr(page, "reload_current", None)
                if callable(reload_current):
                    reload_current()
            writing = self.pages.get("writing")
            if writing is not None:
                writing.refresh_characters()
            relations = self.pages.get("relations")
            if relations is not None:
                relations.refresh()
        elif domain == "relations":
            page = self.pages.get("relations")
            if page is not None:
                page.refresh()
        elif domain == "prompts":
            page = self.pages.get("prompts")
            if page is not None:
                page.refresh_history()
        elif domain == "images":
            page = self.pages.get("images")
            if page is not None:
                page.refresh()
        elif domain == "settings":
            page = self.pages.get("settings")
            if page is not None:
                reload_from_config = getattr(page, "reload_from_config", None)
                if callable(reload_from_config):
                    reload_from_config()
        elif domain == "localgen":
            page = self.pages.get("localgen")
            if page is not None:
                page.refresh()
            settings = self.pages.get("settings")
            if settings is not None:
                reload_from_config = getattr(settings, "reload_from_config", None)
                if callable(reload_from_config):
                    reload_from_config()
        elif domain == "lofter":
            self._refresh_domain("articles")
            page = self.pages.get("lofter")
            if page is not None:
                page.refresh_status()
                page.refresh_drafts()
                page.refresh_articles()
        elif domain == "agent":
            for sub in ("articles", "characters", "relations", "prompts"):
                self._refresh_domain(sub)

    def set_status(self, text: str) -> None:
        self.status.set(text)
        if hasattr(self, "_status_dot"):
            self._status_dot.configure(foreground=COLORS["accent"])

    def show_error(self, message: str) -> None:
        self.set_status(self.t("common.error"))
        if hasattr(self, "_status_dot"):
            self._status_dot.configure(foreground=COLORS["danger"])
        if self.root.winfo_exists():
            messagebox.showerror(self.t("common.error"), message, parent=self.root)

    def confirm_leave_articles(self) -> bool:
        """Let the article editor save or discard pending changes, or cancel."""
        articles = self.pages.get("articles")
        if articles is None:
            return True
        confirm = getattr(articles, "confirm_leave", None)
        if callable(confirm):
            return bool(confirm())
        return True

    def apply_config(self, config: StoryConfig) -> bool:
        if not self.confirm_leave_articles():
            return False
        old_runtime = self.runtime
        self._pending_agent_refresh.clear()
        if self._agent_refresh_job is not None:
            with contextlib.suppress(tk.TclError):
                self.root.after_cancel(self._agent_refresh_job)
            self._agent_refresh_job = None
        self._pending_mobile_refresh.clear()
        if self._mobile_refresh_job is not None:
            with contextlib.suppress(tk.TclError):
                self.root.after_cancel(self._mobile_refresh_job)
            self._mobile_refresh_job = None
        for page in list(self.pages.values()):
            page.close()
            page.destroy()
        with contextlib.suppress(RuntimeError):
            old_runtime.close()
        self.runtime = NativeRuntime(config)
        self.runtime.auto_detect_image_backend()
        self._attach_mobile_notify()
        self.language = language_name(config.app.language)
        self.current_page = ""
        self.pages = _PageRegistry(self._build_page)
        for widget in self.navigation.winfo_children():
            widget.destroy()
        self.nav_buttons = {}
        self.nav_items = {}
        self.theme.rebind(self.runtime.data_dir)
        self._build_navigation()
        self._update_status_meta()
        self.show_page("articles")
        self.theme.after_rebuild()
        return True

    def _update_status_meta(self) -> None:
        config = self.runtime.config
        if config.app.demo_mode:
            self._status_meta.set(self.t("common.demo"))
            return
        model = config.llm.model.strip() or config.llm.provider
        self._status_meta.set(self.t("status.model").format(model=model))

    def refresh_data(self) -> None:
        articles = self.pages.get("articles")
        if articles is not None:
            articles.refresh_list()
            force_reload = getattr(articles, "force_reload", None)
            if callable(force_reload):
                force_reload()
        prompts = self.pages.get("prompts")
        if prompts is not None:
            prompts.refresh_history()
        images = self.pages.get("images")
        if images is not None:
            images.refresh()
        characters = self.pages.get("characters")
        if characters is not None:
            characters.refresh_list()
            reload_current = getattr(characters, "reload_current", None)
            if callable(reload_current):
                reload_current()
        relations = self.pages.get("relations")
        if relations is not None:
            relations.refresh()
        writing = self.pages.get("writing")
        if writing is not None:
            writing.refresh_characters()
        agent = self.pages.get("agent")
        if agent is not None:
            agent.refresh_sessions()

    def run(self) -> None:
        self.root.mainloop()

    def close(self) -> None:
        if getattr(self, "_closed", False):
            return
        if not self.confirm_leave_articles():
            return
        self._closed = True
        self.theme.stop()
        if self._agent_refresh_job is not None:
            with contextlib.suppress(tk.TclError):
                self.root.after_cancel(self._agent_refresh_job)
            self._agent_refresh_job = None
        if self._mobile_refresh_job is not None:
            with contextlib.suppress(tk.TclError):
                self.root.after_cancel(self._mobile_refresh_job)
            self._mobile_refresh_job = None
        for page in list(self.pages.values()):
            page.close()
        try:
            with contextlib.suppress(RuntimeError):
                self.runtime.close()
        finally:
            self.root.destroy()


def enable_dpi_awareness() -> None:
    """Render crisp text on high-DPI Windows displays before Tk starts."""
    if sys.platform != "win32":
        return
    with contextlib.suppress(AttributeError, OSError):
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        return
    with contextlib.suppress(AttributeError, OSError):
        ctypes.windll.user32.SetProcessDPIAware()


def run_native(config: StoryConfig) -> None:
    enable_dpi_awareness()
    app: NativeApplication | None = None
    try:
        app = NativeApplication(config)
        app.run()
    finally:
        if app is not None:
            app.close()
