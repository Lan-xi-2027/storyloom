"""Reusable native Tk widgets and safe cross-thread scheduling."""

from __future__ import annotations

import contextlib
import queue
import threading
import tkinter as tk
from collections.abc import Callable
from tkinter import ttk
from typing import Any

COLORS = {
    "background": "#f4f1e9",
    "sidebar": "#1c2e25",
    "sidebar_active": "#385344",
    "surface": "#fffdf8",
    "ink": "#17241e",
    "muted": "#65746b",
    "accent": "#b6653d",
    "accent_hover": "#945036",
    "line": "#d9ddd5",
}


def text_widget(parent: tk.Misc, *, height: int = 8, wrap: str = "word") -> tk.Text:
    widget = tk.Text(
        parent,
        height=height,
        wrap=wrap,
        undo=True,
        relief="flat",
        borderwidth=0,
        background=COLORS["surface"],
        foreground=COLORS["ink"],
        insertbackground=COLORS["ink"],
        selectbackground="#d8e6d9",
        font=("Microsoft YaHei UI", 10),
        padx=12,
        pady=10,
        spacing1=2,
        spacing3=4,
    )
    return widget


def labeled_text(parent: tk.Misc, label: str, *, height: int = 8) -> tuple[ttk.Frame, tk.Text]:
    frame = ttk.Frame(parent)
    ttk.Label(frame, text=label, style="FieldLabel.TLabel").pack(anchor="w", pady=(0, 5))
    editor = text_widget(frame, height=height)
    editor.pack(fill="both", expand=True)
    return frame, editor


def set_text(widget: tk.Text, content: str) -> None:
    widget.delete("1.0", "end")
    widget.insert("1.0", content)


def get_text(widget: tk.Text) -> str:
    return widget.get("1.0", "end-1c")


class Page(ttk.Frame):
    """Base class for a native page that runs work off the UI thread."""

    def __init__(self, parent: tk.Misc, app: Any):
        super().__init__(parent, padding=24, style="Page.TFrame")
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
        ttk.Label(self, text=subtitle, style="Subtitle.TLabel").pack(anchor="w", pady=(4, 20))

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
