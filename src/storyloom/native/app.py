"""StoryLoom's native Tk application shell."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import ClassVar

from storyloom import __version__
from storyloom.config import StoryConfig

from .articles import ArticlesPage
from .i18n import language_name, translate
from .images import ImagesPage
from .prompts import PromptsPage
from .runtime import NativeRuntime
from .settings import SettingsPage
from .styles import StylesPage
from .widgets import COLORS, Page
from .writing import WritingPage


class NativeApplication:
    """Native desktop application; owns no browser or HTTP server."""

    PAGE_CLASSES: ClassVar[dict[str, type[Page]]] = {
        "articles": ArticlesPage,
        "writing": WritingPage,
        "prompts": PromptsPage,
        "styles": StylesPage,
        "images": ImagesPage,
        "settings": SettingsPage,
    }

    def __init__(self, config: StoryConfig, *, root: tk.Tk | None = None):
        self.runtime = NativeRuntime(config)
        self.language = language_name(config.app.language)
        self.root = root or tk.Tk()
        self.root.title("StoryLoom")
        self.root.geometry("1360x880")
        self.root.minsize(1040, 700)
        self.root.configure(background=COLORS["background"])
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self._configure_style()
        self.shell = ttk.Frame(self.root)
        self.shell.pack(fill="both", expand=True)
        self.navigation = tk.Frame(
            self.shell, background=COLORS["sidebar"], width=210, padx=16, pady=22
        )
        self.navigation.pack(side="left", fill="y")
        self.navigation.pack_propagate(False)
        self.container = ttk.Frame(self.shell, style="Page.TFrame")
        self.container.pack(side="left", fill="both", expand=True)
        self.status = tk.StringVar(value=self.t("common.ready"))
        status = ttk.Label(
            self.root, textvariable=self.status, style="Status.TLabel", padding=(14, 6)
        )
        status.pack(fill="x", side="bottom")
        self.nav_buttons: dict[str, tk.Button] = {}
        self.pages: dict[str, Page] = {}
        self.current_page = ""
        self._build_navigation()
        for name, page_class in self.PAGE_CLASSES.items():
            self.pages[name] = page_class(self.container, self)
        self.show_page("articles")
        self.root.after(100, self.root.focus_force)

    def _configure_style(self) -> None:
        style = ttk.Style(self.root)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        family = "Microsoft YaHei UI"
        style.configure(".", font=(family, 10), background=COLORS["background"])
        style.configure("Page.TFrame", background=COLORS["background"])
        style.configure("TFrame", background=COLORS["background"])
        style.configure("TLabel", background=COLORS["background"], foreground=COLORS["ink"])
        style.configure("Title.TLabel", font=(family, 22, "bold"))
        style.configure("Subtitle.TLabel", foreground=COLORS["muted"], font=(family, 10))
        style.configure("FieldLabel.TLabel", font=(family, 10, "bold"))
        style.configure("Status.TLabel", background="#e8e5dc", foreground=COLORS["muted"])
        style.configure("TButton", padding=(12, 7), borderwidth=0, focuscolor=COLORS["accent"])
        style.map("TButton", background=[("active", "#e1e5dd")])
        style.configure("Accent.TButton", background=COLORS["accent"], foreground="white")
        style.map("Accent.TButton", background=[("active", COLORS["accent_hover"])])
        style.configure("TEntry", padding=7, fieldbackground=COLORS["surface"])
        style.configure("TCombobox", padding=6, fieldbackground=COLORS["surface"])
        style.configure("Treeview", rowheight=30, fieldbackground=COLORS["surface"])
        style.map("Treeview", background=[("selected", COLORS["sidebar_active"])])
        style.configure("TNotebook", background=COLORS["background"], borderwidth=0)
        style.configure("TNotebook.Tab", padding=(12, 7))
        style.configure("TLabelframe", background=COLORS["background"])
        style.configure("TLabelframe.Label", background=COLORS["background"])

    def _build_navigation(self) -> None:
        tk.Label(
            self.navigation,
            text="StoryLoom",
            background=COLORS["sidebar"],
            foreground="#f5f0e4",
            font=("Microsoft YaHei UI", 20, "bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, 3))
        tk.Label(
            self.navigation,
            text=self.t("app.tagline"),
            background=COLORS["sidebar"],
            foreground="#b7c5ba",
            wraplength=170,
            justify="left",
        ).pack(fill="x", pady=(0, 26))
        keys = {
            "articles": "nav.library",
            "writing": "nav.writing",
            "prompts": "nav.prompts",
            "styles": "nav.styles",
            "images": "nav.images",
            "settings": "nav.settings",
        }
        for name, key in keys.items():
            button = tk.Button(
                self.navigation,
                text=self.t(key),
                anchor="w",
                relief="flat",
                borderwidth=0,
                padx=14,
                pady=12,
                background=COLORS["sidebar"],
                foreground="#e6ece5",
                activebackground=COLORS["sidebar_active"],
                activeforeground="white",
                font=("Microsoft YaHei UI", 10),
                cursor="hand2",
                command=lambda selected=name: self.show_page(selected),
            )
            button.pack(fill="x", pady=2)
            self.nav_buttons[name] = button
        mode = self.t("common.demo") if self.runtime.config.app.demo_mode else "Local / 本地"
        tk.Label(
            self.navigation,
            text=f"{mode}\nv{__version__}",
            background=COLORS["sidebar"],
            foreground="#9eb0a3",
            justify="left",
        ).pack(side="bottom", anchor="w")

    def t(self, key: str) -> str:
        return translate(key, self.language)

    def show_page(self, name: str) -> None:
        if self.current_page:
            self.pages[self.current_page].pack_forget()
        self.current_page = name
        self.pages[name].pack(fill="both", expand=True)
        self.pages[name].on_show()
        for item, button in self.nav_buttons.items():
            button.configure(
                background=COLORS["sidebar_active"] if item == name else COLORS["sidebar"]
            )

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
        self._build_navigation()
        for name, page_class in self.PAGE_CLASSES.items():
            self.pages[name] = page_class(self.container, self)
        self.show_page("articles")

    def refresh_data(self) -> None:
        self.pages["articles"].refresh_list()
        self.pages["prompts"].refresh_history()
        self.pages["images"].refresh()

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


def run_native(config: StoryConfig) -> None:
    app: NativeApplication | None = None
    try:
        app = NativeApplication(config)
        app.run()
    finally:
        if app is not None:
            app.close()
