"""Reusable native Tk widgets and safe cross-thread scheduling."""

from __future__ import annotations

import contextlib
import queue
import threading
import tkinter as tk
from collections.abc import Callable
from tkinter import ttk
from typing import Any

FONT_FAMILY = "Microsoft YaHei UI"

COLORS = {
    "background": "#f4f5fa",
    "surface": "#ffffff",
    "surface_alt": "#f8f9fd",
    "sidebar": "#15172c",
    "sidebar_hover": "#1d2040",
    "sidebar_active": "#2a2d55",
    "sidebar_text": "#d5d8ee",
    "sidebar_muted": "#8d92b5",
    "ink": "#161a33",
    "muted": "#667085",
    "subtle": "#98a0b3",
    "accent": "#5b5bd6",
    "accent_hover": "#4949c4",
    "accent_soft": "#eceafe",
    "line": "#e4e7f0",
    "line_strong": "#ccd2e2",
    "danger": "#d14343",
    "danger_hover": "#b53535",
    "danger_soft": "#fdecec",
    "success": "#15803d",
    "selection": "#e4e2ff",
}

NAV_ITEMS: tuple[tuple[str, str, str], ...] = (
    ("articles", "▤", "nav.library"),
    ("writing", "✎", "nav.writing"),
    ("agent", "◆", "nav.agent"),
    ("characters", "◉", "nav.characters"),
    ("relations", "◎", "nav.relations"),
    ("prompts", "✦", "nav.prompts"),
    ("styles", "◈", "nav.styles"),
    ("images", "▣", "nav.images"),
    ("settings", "⚙", "nav.settings"),
)


def text_widget(parent: tk.Misc, *, height: int = 8, wrap: str = "word") -> tk.Text:
    widget = tk.Text(
        parent,
        height=height,
        wrap=wrap,
        undo=True,
        relief="flat",
        borderwidth=0,
        highlightthickness=1,
        highlightbackground=COLORS["line"],
        highlightcolor=COLORS["accent"],
        background=COLORS["surface"],
        foreground=COLORS["ink"],
        insertbackground=COLORS["ink"],
        selectbackground=COLORS["selection"],
        selectforeground=COLORS["ink"],
        font=(FONT_FAMILY, 10),
        padx=12,
        pady=10,
        spacing1=3,
        spacing3=5,
    )
    return widget


def labeled_text(parent: tk.Misc, label: str, *, height: int = 8) -> tuple[ttk.Frame, tk.Text]:
    frame = ttk.Frame(parent, style="Card.TFrame")
    ttk.Label(frame, text=label, style="CardLabel.TLabel").pack(anchor="w", pady=(0, 6))
    editor = text_widget(frame, height=height)
    editor.pack(fill="both", expand=True)
    return frame, editor


def set_text(widget: tk.Text, content: str) -> None:
    widget.delete("1.0", "end")
    widget.insert("1.0", content)


def get_text(widget: tk.Text) -> str:
    return widget.get("1.0", "end-1c")


class Card(tk.Frame):
    """White surface panel with a subtle one-pixel border and padded body."""

    def __init__(self, parent: tk.Misc, *, padding: int = 18, **kwargs: Any):
        super().__init__(
            parent,
            background=COLORS["surface"],
            highlightbackground=COLORS["line"],
            highlightthickness=1,
            bd=0,
            **kwargs,
        )
        self.body = tk.Frame(self, background=COLORS["surface"])
        self.body.pack(fill="both", expand=True, padx=padding, pady=padding)


class ScrollableFrame(tk.Frame):
    """Vertical scroll container; place content inside ``inner``."""

    def __init__(self, parent: tk.Misc):
        super().__init__(parent, background=COLORS["background"])
        self.canvas = tk.Canvas(self, background=COLORS["background"], highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, background=COLORS["background"])
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")
        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.bind_all("<MouseWheel>", self._on_wheel)

    def _on_inner_configure(self, _event: tk.Event | None = None) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event: tk.Event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)

    def _on_wheel(self, event: tk.Event) -> None:
        widget = self.winfo_containing(event.x_root, event.y_root)
        if widget is None or not str(widget).startswith(str(self)):
            return
        if self.inner.winfo_height() <= self.canvas.winfo_height():
            return
        self.canvas.yview_scroll(int(-event.delta / 120), "units")

    def destroy(self) -> None:
        with contextlib.suppress(tk.TclError):
            self.unbind_all("<MouseWheel>")
        super().destroy()


class NavButton(tk.Frame):
    """Sidebar navigation item with an icon, label, and accent indicator bar."""

    def __init__(
        self,
        parent: tk.Misc,
        icon: str,
        text: str,
        command: Callable[[], None],
        *,
        pady: int = 9,
    ):
        super().__init__(parent, background=COLORS["sidebar"], cursor="hand2")
        self.command = command
        self.active = False
        self.indicator = tk.Frame(self, width=3, background=COLORS["sidebar"])
        self.indicator.pack(side="left", fill="y", padx=(0, 0))
        self.icon = tk.Label(
            self,
            text=icon,
            background=COLORS["sidebar"],
            foreground=COLORS["sidebar_muted"],
            font=(FONT_FAMILY, 11),
            width=2,
            anchor="center",
        )
        self.icon.pack(side="left", padx=(10, 4), pady=pady)
        self.label = tk.Label(
            self,
            text=text,
            background=COLORS["sidebar"],
            foreground=COLORS["sidebar_text"],
            font=(FONT_FAMILY, 10),
            anchor="w",
        )
        self.label.pack(side="left", fill="x", expand=True, pady=pady)
        for widget in (self, self.icon, self.label):
            widget.bind("<Button-1>", self._clicked)
            widget.bind("<Enter>", self._entered)
            widget.bind("<Leave>", self._left)

    def _clicked(self, _event: tk.Event | None = None) -> None:
        self.command()

    def _entered(self, _event: tk.Event | None = None) -> None:
        if not self.active:
            self._paint(COLORS["sidebar_hover"], COLORS["sidebar_text"], COLORS["sidebar_muted"])

    def _left(self, _event: tk.Event | None = None) -> None:
        if not self.active:
            self._paint(COLORS["sidebar"], COLORS["sidebar_text"], COLORS["sidebar_muted"])

    def _paint(self, background: str, foreground: str, icon: str) -> None:
        self.configure(background=background)
        if not self.active:
            self.indicator.configure(background=background)
        self.icon.configure(background=background, foreground=icon)
        self.label.configure(background=background, foreground=foreground)

    def set_active(self, active: bool) -> None:
        self.active = active
        if active:
            self.configure(background=COLORS["sidebar_active"])
            self.indicator.configure(background=COLORS["accent"])
            self.icon.configure(
                background=COLORS["sidebar_active"], foreground=COLORS["accent_soft"]
            )
            self.label.configure(
                background=COLORS["sidebar_active"],
                foreground="#ffffff",
                font=(FONT_FAMILY, 10, "bold"),
            )
        else:
            self.configure(background=COLORS["sidebar"])
            self.indicator.configure(background=COLORS["sidebar"])
            self.icon.configure(background=COLORS["sidebar"], foreground=COLORS["sidebar_muted"])
            self.label.configure(
                background=COLORS["sidebar"],
                foreground=COLORS["sidebar_text"],
                font=(FONT_FAMILY, 10),
            )


class Page(ttk.Frame):
    """Base class for a native page that runs work off the UI thread."""

    def __init__(self, parent: tk.Misc, app: Any):
        super().__init__(parent, padding=28, style="Page.TFrame")
        self.app = app
        self.runtime = app.runtime
        self._events: queue.Queue[tuple[Callable[..., None], tuple[Any, ...]]] = queue.Queue()
        self._closed = False
        self._after_id: str | None = None
        self._build()

    def t(self, key: str) -> str:
        return self.app.t(key)

    def _build(self) -> None:
        raise NotImplementedError

    def heading(self, title: str, subtitle: str) -> None:
        ttk.Label(self, text=title, style="Title.TLabel").pack(anchor="w")
        ttk.Label(self, text=subtitle, style="Subtitle.TLabel").pack(anchor="w", pady=(6, 20))

    def run_background(
        self,
        work: Callable[[], Any],
        done: Callable[[Any], None],
        *,
        busy: bool = True,
    ) -> None:
        if busy:
            self.app.set_status(self.t("common.working"))

        def worker() -> None:
            try:
                result = work()
            except Exception as exc:
                self._events.put((self.app.show_error, (str(exc),)))
            else:
                self._events.put((done, (result,)))
            finally:
                if busy:
                    self._events.put((self.app.set_status, (self.t("common.ready"),)))

        threading.Thread(target=worker, name="storyloom-native-task", daemon=True).start()
        self._after_id = self.after(60, self._drain)

    def _drain(self) -> None:
        if self._closed:
            return
        try:
            while True:
                callback, arguments = self._events.get_nowait()
                callback(*arguments)
        except queue.Empty:
            pass
        self._after_id = self.after(60, self._drain)

    def on_show(self) -> None:
        pass

    def close(self) -> None:
        self._closed = True
        if self._after_id is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(self._after_id)
            self._after_id = None
