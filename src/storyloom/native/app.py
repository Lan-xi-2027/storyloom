"""StoryLoom's native Tk application shell."""

from __future__ import annotations

import contextlib
import ctypes
import sys
import time
import tkinter as tk
from tkinter import messagebox, ttk
from typing import ClassVar

from storyloom import __version__
from storyloom.config import StoryConfig

from .agent import AgentPage
from .articles import ArticlesPage
from .characters import CharactersPage
from .i18n import language_name, translate
from .images import ImagesPage
from .prompts import PromptsPage
from .relations import RelationsPage
from .runtime import NativeRuntime
from .settings import SettingsPage
from .styles import StylesPage
from .widgets import COLORS, FONT_FAMILY, NAV_ITEMS, NavButton, Page
from .writing import WritingPage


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
        "settings": SettingsPage,
    }

    def __init__(self, config: StoryConfig, *, root: tk.Tk | None = None):
        self.runtime = NativeRuntime(config)
        self.language = language_name(config.app.language)
        self.root = root or create_tk_root()
        self.root.title("StoryLoom")
        width = min(1360, max(1080, self.root.winfo_screenwidth() - 96))
        height = min(860, max(700, self.root.winfo_screenheight() - 120))
        self.root.geometry(f"{width}x{height}")
        self.root.minsize(1080, 700)
        self.root.configure(background=COLORS["background"])
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        scaling = 1.0
        with contextlib.suppress(tk.TclError, ValueError):
            scaling = float(self.root.tk.call("tk", "scaling"))
        self._compact_navigation = scaling >= 1.75
        self._configure_style()
        self.shell = ttk.Frame(self.root)
        self.shell.pack(fill="both", expand=True)
        self.navigation = tk.Frame(
            self.shell,
            background=COLORS["sidebar"],
            width=228,
            padx=14,
            pady=10 if self._compact_navigation else 22,
        )
        self.navigation.pack(side="left", fill="y")
        self.navigation.pack_propagate(False)
        self.container = ttk.Frame(self.shell, style="Page.TFrame")
        self.container.pack(side="left", fill="both", expand=True)
        self.status = tk.StringVar(value=self.t("common.ready"))
        status_bar = tk.Frame(self.root, background=COLORS["line"], height=1)
        status_bar.pack(fill="x", side="bottom", before=self.shell)
        self._status_bar = status_bar
        status = ttk.Label(
            self.root, textvariable=self.status, style="Status.TLabel", padding=(18, 9)
        )
        status.pack(fill="x", side="bottom", before=status_bar)
        self.nav_buttons: dict[str, tk.Label] = {}
        self.nav_items: dict[str, NavButton] = {}
        self.pages: dict[str, Page] = {}
        self.current_page = ""
        self._build_navigation()
        for name, page_class in self.PAGE_CLASSES.items():
            self.pages[name] = page_class(self.container, self)
        self.show_page("articles")
        self.root.after(100, self.root.focus_force)
        self._bind_shortcuts()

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
            font=(family, 10),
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
            "TButton",
            padding=(14, 8),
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
            background=[("pressed", COLORS["accent_soft"]), ("active", COLORS["surface_alt"])],
            foreground=[("disabled", COLORS["subtle"])],
            bordercolor=[("focus", COLORS["accent"])],
        )
        style.configure(
            "Accent.TButton",
            background=COLORS["accent"],
            foreground="#ffffff",
            bordercolor=COLORS["accent"],
            lightcolor=COLORS["accent"],
            darkcolor=COLORS["accent"],
            borderwidth=0,
            font=(family, 10, "bold"),
        )
        style.map(
            "Accent.TButton",
            background=[
                ("pressed", COLORS["accent_hover"]),
                ("active", COLORS["accent_hover"]),
                ("disabled", "#b9b8ef"),
            ],
            foreground=[("disabled", "#f2f1ff")],
        )
        style.configure(
            "Danger.TButton",
            background=COLORS["surface"],
            foreground=COLORS["danger"],
            bordercolor="#f0c9c9",
            lightcolor=COLORS["surface"],
            darkcolor=COLORS["surface"],
        )
        style.map(
            "Danger.TButton",
            background=[("pressed", COLORS["danger_soft"]), ("active", COLORS["danger_soft"])],
        )
        style.configure(
            "Ghost.TButton",
            background=COLORS["background"],
            foreground=COLORS["muted"],
            borderwidth=0,
            lightcolor=COLORS["background"],
            darkcolor=COLORS["background"],
        )
        style.configure("Compact.TButton", padding=(6, 4))
        style.map(
            "Ghost.TButton",
            background=[("active", COLORS["surface_alt"])],
            foreground=[("active", COLORS["ink"])],
        )
        style.configure(
            "TEntry",
            padding=8,
            fieldbackground=COLORS["surface"],
            foreground=COLORS["ink"],
            insertcolor=COLORS["ink"],
            bordercolor=COLORS["line_strong"],
            lightcolor=COLORS["surface"],
            darkcolor=COLORS["surface"],
        )
        style.map("TEntry", bordercolor=[("focus", COLORS["accent"])])
        style.configure(
            "TCombobox",
            padding=7,
            fieldbackground=COLORS["surface"],
            foreground=COLORS["ink"],
            arrowcolor=COLORS["muted"],
            bordercolor=COLORS["line_strong"],
            lightcolor=COLORS["surface"],
            darkcolor=COLORS["surface"],
            background=COLORS["surface"],
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", COLORS["surface"]), ("disabled", COLORS["surface_alt"])],
            foreground=[("readonly", COLORS["ink"])],
            bordercolor=[("focus", COLORS["accent"])],
        )
        style.configure(
            "TSpinbox",
            padding=6,
            fieldbackground=COLORS["surface"],
            foreground=COLORS["ink"],
            arrowcolor=COLORS["muted"],
            bordercolor=COLORS["line_strong"],
        )
        style.configure(
            "Treeview",
            rowheight=34,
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
            foreground=[("selected", COLORS["ink"])],
        )
        style.configure(
            "Treeview.Heading",
            background=COLORS["surface_alt"],
            foreground=COLORS["muted"],
            relief="flat",
            font=(family, 9, "bold"),
            padding=(8, 8),
        )
        style.map("Treeview.Heading", background=[("active", COLORS["surface_alt"])])
        style.configure(
            "TNotebook",
            background=COLORS["surface"],
            borderwidth=0,
            tabmargins=(0, 0, 0, 0),
        )
        style.configure(
            "TNotebook.Tab",
            padding=(16, 8),
            background=COLORS["surface_alt"],
            foreground=COLORS["muted"],
            borderwidth=0,
            font=(family, 10),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", COLORS["surface"]), ("active", COLORS["accent_soft"])],
            foreground=[("selected", COLORS["accent"])],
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
            foreground=[("selected", COLORS["accent"])],
        )
        style.configure(
            "TCheckbutton",
            background=COLORS["background"],
            foreground=COLORS["ink"],
            font=(family, 10),
            focuscolor=COLORS["accent"],
        )
        style.map("TCheckbutton", background=[("active", COLORS["background"])])
        style.configure("Card.TRadiobutton", background=COLORS["surface"])
        style.configure("Card.TCheckbutton", background=COLORS["surface"])
        style.configure("TPanedwindow", background=COLORS["background"])
        style.configure("Sash", sashthickness=8, gripcount=0, background=COLORS["background"])
        style.configure(
            "Vertical.TScrollbar",
            background=COLORS["surface_alt"],
            troughcolor=COLORS["surface"],
            bordercolor=COLORS["surface"],
            arrowcolor=COLORS["muted"],
        )
        style.configure(
            "Horizontal.TScrollbar",
            background=COLORS["surface_alt"],
            troughcolor=COLORS["surface"],
            bordercolor=COLORS["surface"],
            arrowcolor=COLORS["muted"],
        )

    def _build_navigation(self) -> None:
        compact = self._compact_navigation
        brand = tk.Frame(self.navigation, background=COLORS["sidebar"])
        brand.pack(fill="x", pady=(0, 2 if compact else 4))
        tk.Label(
            brand,
            text="✦",
            background=COLORS["sidebar"],
            foreground=COLORS["accent"],
            font=(FONT_FAMILY, 20, "bold"),
        ).pack(side="left", padx=(6, 8))
        tk.Label(
            brand,
            text="StoryLoom",
            background=COLORS["sidebar"],
            foreground="#ffffff",
            font=(FONT_FAMILY, 17, "bold"),
            anchor="w",
        ).pack(side="left")
        tk.Label(
            self.navigation,
            text=self.t("app.tagline"),
            background=COLORS["sidebar"],
            foreground=COLORS["sidebar_muted"],
            wraplength=185,
            justify="left",
            font=(FONT_FAMILY, 9),
        ).pack(fill="x", pady=(0, 8 if compact else 22), padx=6)
        for name, icon, key in NAV_ITEMS:
            button = NavButton(
                self.navigation,
                icon,
                self.t(key),
                lambda selected=name: self.show_page(selected),
                pady=2 if compact else 9,
            )
            button.pack(fill="x", pady=2)
            self.nav_items[name] = button
            self.nav_buttons[name] = button.label
        footer = tk.Frame(self.navigation, background=COLORS["sidebar"])
        footer.pack(side="bottom", fill="x", pady=(4 if compact else 12, 0))
        mode = self.t("common.demo") if self.runtime.config.app.demo_mode else "Local / 本地"
        badge = tk.Frame(footer, background=COLORS["sidebar_active"], padx=8, pady=4)
        badge.pack(anchor="w", pady=(0, 4 if compact else 8))
        tk.Label(
            badge,
            text=mode,
            background=COLORS["sidebar_active"],
            foreground=COLORS["sidebar_text"],
            font=(FONT_FAMILY, 9),
        ).pack()
        tk.Label(
            footer,
            text=f"StoryLoom v{__version__}",
            background=COLORS["sidebar"],
            foreground=COLORS["sidebar_muted"],
            font=(FONT_FAMILY, 8),
        ).pack(anchor="w")

    def t(self, key: str) -> str:
        return translate(key, self.language)

    def show_page(self, name: str) -> None:
        if self.current_page:
            self.pages[self.current_page].pack_forget()
        self.current_page = name
        self.pages[name].pack(fill="both", expand=True)
        self.pages[name].on_show()
        for item, button in self.nav_items.items():
            button.set_active(item == name)

    def set_status(self, text: str) -> None:
        self.status.set(text)

    def show_error(self, message: str) -> None:
        self.set_status(self.t("common.error"))
        if self.root.winfo_exists():
            messagebox.showerror(self.t("common.error"), message, parent=self.root)

    def apply_config(self, config: StoryConfig) -> None:
        old_runtime = self.runtime
        for page in self.pages.values():
            page.close()
            page.destroy()
        old_runtime.close()
        self.runtime = NativeRuntime(config)
        self.language = language_name(config.app.language)
        self.pages = {}
        for widget in self.navigation.winfo_children():
            widget.destroy()
        self.nav_buttons = {}
        self.nav_items = {}
        self._build_navigation()
        for name, page_class in self.PAGE_CLASSES.items():
            self.pages[name] = page_class(self.container, self)
        self.show_page("articles")

    def refresh_data(self) -> None:
        self.pages["articles"].refresh_list()
        self.pages["prompts"].refresh_history()
        self.pages["images"].refresh()
        characters = self.pages.get("characters")
        if characters is not None:
            characters.refresh_list()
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
        self._closed = True
        for page in self.pages.values():
            page.close()
        try:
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
