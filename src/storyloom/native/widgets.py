"""Reusable native Tk widgets and safe cross-thread scheduling."""

from __future__ import annotations

import contextlib
import queue
import threading
import tkinter as tk
import weakref
from collections.abc import Callable
from tkinter import ttk
from typing import Any, ClassVar

FONT_FAMILY = "Microsoft YaHei UI"

COLORS = {
    "background": "#f3f4fb",
    "surface": "#ffffff",
    "surface_alt": "#f8f9fe",
    "surface_soft": "#eef1fb",
    "sidebar": "#13142e",
    "sidebar_hover": "#1f2148",
    "sidebar_active": "#2d3175",
    "sidebar_active_text": "#ffffff",
    "sidebar_title": "#ffffff",
    "sidebar_text": "#dcdff4",
    "sidebar_muted": "#8f95bd",
    "sidebar_line": "#282c55",
    "sidebar_online": "#5eead4",
    "ink": "#181b35",
    "muted": "#5c6382",
    "subtle": "#959cb9",
    "on_accent": "#ffffff",
    "on_accent_disabled": "#f4f4ff",
    "accent": "#5a58d6",
    "accent_hover": "#4a48c6",
    "accent_pressed": "#3e3cb4",
    "accent_soft": "#efeeff",
    "accent_ink": "#3a37b8",
    "accent_disabled": "#b9b8ef",
    "accent_2": "#0ea5a4",
    "accent_2_soft": "#e2f7f6",
    "gold": "#e4a578",
    "gold_soft": "#fdf1e7",
    "line": "#e5e8f4",
    "line_strong": "#cbd1e4",
    "card_shadow": "#dde2f1",
    "danger": "#d24747",
    "danger_hover": "#b93a3a",
    "danger_soft": "#fdeeee",
    "danger_line": "#f1cccc",
    "danger_line_active": "#e5b3b3",
    "success": "#16824a",
    "success_soft": "#e8f7ef",
    "warning": "#b45309",
    "warning_soft": "#fef3e2",
    "selection": "#e4e1ff",
    "selection_ink": "#2c2a95",
}

NAV_ITEMS: tuple[tuple[str, str, str], ...] = (
    ("articles", "▤", "nav.library"),
    ("writing", "✎", "nav.writing"),
    ("agent", "◆", "nav.agent"),
    ("lofter", "✉", "nav.lofter"),
    ("characters", "◉", "nav.characters"),
    ("relations", "◎", "nav.relations"),
    ("prompts", "✦", "nav.prompts"),
    ("styles", "◈", "nav.styles"),
    ("images", "▣", "nav.images"),
    ("localgen", "◫", "nav.localgen"),
    ("appearance", "◐", "nav.appearance"),
    ("settings", "⚙", "nav.settings"),
    ("mobile", "▢", "nav.mobile"),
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
        selectforeground=COLORS["selection_ink"],
        selectborderwidth=0,
        font=(FONT_FAMILY, 10),
        padx=14,
        pady=12,
        spacing1=4,
        spacing3=6,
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
    """White surface panel with a soft bottom shadow and padded body."""

    def __init__(self, parent: tk.Misc, *, padding: int = 18, **kwargs: Any):
        super().__init__(
            parent,
            background=COLORS["card_shadow"],
            bd=0,
            highlightthickness=0,
            **kwargs,
        )
        self.surface = tk.Frame(
            self,
            background=COLORS["surface"],
            highlightbackground=COLORS["line"],
            highlightcolor=COLORS["line"],
            highlightthickness=1,
            bd=0,
        )
        self.surface.pack(fill="both", expand=True, pady=(0, 3), padx=(0, 1))
        self.body = tk.Frame(self.surface, background=COLORS["surface"])
        self.body.pack(fill="both", expand=True, padx=padding, pady=padding)


def section_title(parent: tk.Misc, text: str) -> tk.Frame:
    """Card heading with a short accent bar to make sections easy to scan."""
    holder = tk.Frame(parent, background=COLORS["surface"])
    tk.Frame(holder, background=COLORS["accent"], width=3, height=14).pack(
        side="left", padx=(0, 8), pady=2
    )
    ttk.Label(holder, text=text, style="CardTitle.TLabel").pack(side="left")
    return holder


def round_rect(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    radius: float,
    **kwargs: Any,
) -> int:
    """Draw a rounded rectangle (smoothed polygon) and return its item id."""
    radius = max(0.0, min(radius, (x2 - x1) / 2, (y2 - y1) / 2))
    points = [
        x1 + radius,
        y1,
        x2 - radius,
        y1,
        x2,
        y1,
        x2,
        y1 + radius,
        x2,
        y2 - radius,
        x2,
        y2,
        x2 - radius,
        y2,
        x1 + radius,
        y2,
        x1,
        y2,
        x1,
        y2 - radius,
        x1,
        y1 + radius,
        x1,
        y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=16, **kwargs)


class ScrollableFrame(tk.Frame):
    """Vertical scroll container; place content inside ``inner``.

    One shared mouse-wheel router serves every live instance, so pages that
    create their own scroll containers never unbind each other's wheel events.
    """

    _live: ClassVar[weakref.WeakSet] = weakref.WeakSet()
    _roots: ClassVar[weakref.WeakSet] = weakref.WeakSet()
    _OWN_WHEEL_CLASSES: ClassVar[frozenset[str]] = frozenset({"Text", "Listbox", "Treeview"})

    def __init__(self, parent: tk.Misc, *, background: str | None = None):
        self.background = background or COLORS["background"]
        super().__init__(parent, background=self.background)
        # Keep the requested canvas width tiny: Tk's default 10c request grows with
        # display scaling and would otherwise push the scrollbar out of the frame.
        self.canvas = tk.Canvas(
            self,
            width=1,
            height=1,
            background=self.background,
            highlightthickness=0,
            bd=0,
            yscrollincrement=24,
        )
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, background=self.background)
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<MouseWheel>", self._on_canvas_wheel, add="+")
        ScrollableFrame._live.add(self)
        self._register_wheel_router()
        self.bind("<Destroy>", self._on_destroy, add="+")

    # -- wheel router -----------------------------------------------------------
    def _register_wheel_router(self) -> None:
        with contextlib.suppress(tk.TclError):
            root = self._root()
            if root in ScrollableFrame._roots:
                return
            ScrollableFrame._roots.add(root)
            root.bind_all("<MouseWheel>", ScrollableFrame._route_wheel, add="+")
            root.bind_all("<Button-4>", ScrollableFrame._route_linux_wheel, add="+")
            root.bind_all("<Button-5>", ScrollableFrame._route_linux_wheel, add="+")

    @staticmethod
    def _containing_frame(widget: tk.Misc | None) -> ScrollableFrame | None:
        node: tk.Misc | None = widget
        while node is not None:
            if isinstance(node, ScrollableFrame):
                return node
            node = getattr(node, "master", None)
        return None

    @staticmethod
    def _route_wheel(event: tk.Event) -> str | None:
        target = ScrollableFrame._pointer_target(event)
        frame = ScrollableFrame._containing_frame(target)
        if frame is None or frame._owns_wheel(target):
            return None
        return frame.scroll_wheel(event.delta)

    @staticmethod
    def _route_linux_wheel(event: tk.Event) -> str | None:
        target = ScrollableFrame._pointer_target(event)
        frame = ScrollableFrame._containing_frame(target)
        if frame is None or frame._owns_wheel(target):
            return None
        return frame.scroll_wheel(120 if event.num == 4 else -120)

    @staticmethod
    def _pointer_target(event: tk.Event) -> tk.Misc | None:
        try:
            target = event.widget.winfo_containing(event.x_root, event.y_root)
        except (tk.TclError, AttributeError, KeyError):
            target = None
        return target if target is not None else event.widget

    @staticmethod
    def _owns_wheel(target: tk.Misc | None) -> bool:
        """Return True when the widget scrolls itself (text, list, tree)."""
        try:
            return target is not None and target.winfo_class() in ScrollableFrame._OWN_WHEEL_CLASSES
        except tk.TclError:
            return False

    def scroll_wheel(self, delta: int) -> str | None:
        try:
            steps = int(-delta / 120)
        except (TypeError, ValueError):
            steps = 0
        if steps == 0:
            return None
        if self.inner.winfo_reqheight() <= self.canvas.winfo_height():
            return None
        self.canvas.yview_scroll(steps * 2, "units")
        return "break"

    def _on_canvas_wheel(self, event: tk.Event) -> str | None:
        return self.scroll_wheel(event.delta)

    # -- geometry ----------------------------------------------------------------
    def _on_inner_configure(self, _event: tk.Event | None = None) -> None:
        self.refresh()

    def _on_canvas_configure(self, event: tk.Event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)
        self.refresh()

    def refresh(self) -> None:
        """Recompute the scrollable region after content or size changes."""
        with contextlib.suppress(tk.TclError):
            width = self.canvas.winfo_width() or self.inner.winfo_reqwidth()
            height = max(self.inner.winfo_reqheight(), self.canvas.winfo_height())
            self.canvas.configure(scrollregion=(0, 0, width, height))

    def scroll_to_top(self) -> None:
        with contextlib.suppress(tk.TclError):
            self.canvas.yview_moveto(0)

    def scroll_to_widget(self, widget: tk.Misc, *, margin: int = 12) -> None:
        """Scroll so ``widget`` (a descendant of ``inner``) is in view near the top."""
        with contextlib.suppress(tk.TclError):
            self.update_idletasks()
            self.refresh()
            if not widget.winfo_exists() or not widget.winfo_ismapped():
                return
            total = max(self.inner.winfo_reqheight(), self.canvas.winfo_height())
            viewport = self.canvas.winfo_height()
            if total <= viewport or total <= 0:
                return
            top = widget.winfo_rooty() - self.inner.winfo_rooty()
            self.canvas.yview_moveto(min(1.0, max(0.0, (top - margin) / total)))

    def _on_destroy(self, _event: tk.Event | None = None) -> None:
        ScrollableFrame._live.discard(self)

    def destroy(self) -> None:
        ScrollableFrame._live.discard(self)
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
        compact: bool = False,
    ):
        super().__init__(parent, background=COLORS["sidebar"], cursor="hand2")
        self.command = command
        self.active = False
        self._compact = compact
        self._icon_size = 9 if compact else 11
        self._label_size = 9 if compact else 10
        self.indicator = tk.Frame(self, width=3, background=COLORS["sidebar"])
        self.indicator.pack(side="left", fill="y", padx=(0, 0))
        self.icon = tk.Label(
            self,
            text=icon,
            background=COLORS["sidebar"],
            foreground=COLORS["sidebar_muted"],
            font=(FONT_FAMILY, self._icon_size),
            width=2,
            anchor="center",
        )
        self.icon.pack(side="left", padx=(11, 5), pady=pady)
        self.label = tk.Label(
            self,
            text=text,
            background=COLORS["sidebar"],
            foreground=COLORS["sidebar_text"],
            font=(FONT_FAMILY, self._label_size),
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
                foreground=COLORS["sidebar_active_text"],
                font=(FONT_FAMILY, self._label_size, "bold"),
            )
        else:
            self.configure(background=COLORS["sidebar"])
            self.indicator.configure(background=COLORS["sidebar"])
            self.icon.configure(background=COLORS["sidebar"], foreground=COLORS["sidebar_muted"])
            self.label.configure(
                background=COLORS["sidebar"],
                foreground=COLORS["sidebar_text"],
                font=(FONT_FAMILY, self._label_size),
            )


class Page(ttk.Frame):
    """Base class for a native page that runs work off the UI thread."""

    def __init__(self, parent: tk.Misc, app: Any):
        super().__init__(parent, padding=26, style="Page.TFrame")
        self.app = app
        self.runtime = app.runtime
        self._events: queue.Queue[tuple[Callable[..., None], tuple[Any, ...]]] = queue.Queue()
        self._closed = False
        self._after_id: str | None = None
        self._pending_tasks = 0
        self._build()

    def t(self, key: str) -> str:
        return self.app.t(key)

    def _build(self) -> None:
        raise NotImplementedError

    def heading(self, title: str, subtitle: str) -> None:
        header = tk.Frame(self, background=COLORS["background"])
        header.pack(fill="x", pady=(0, 16))
        tk.Frame(header, background=COLORS["accent"], width=30, height=3).pack(anchor="w")
        ttk.Label(header, text=title, style="Title.TLabel").pack(anchor="w", pady=(7, 0))
        ttk.Label(header, text=subtitle, style="Subtitle.TLabel").pack(anchor="w", pady=(2, 0))

    def run_background(
        self,
        work: Callable[[], Any],
        done: Callable[[Any], None],
        *,
        busy: bool = True,
        failed: Callable[[BaseException], None] | None = None,
    ) -> None:
        if busy:
            self.app.set_status(self.t("common.working"))
        self._pending_tasks += 1

        def worker() -> None:
            try:
                result = work()
            except Exception as exc:
                self._events.put((self.app.show_error, (str(exc),)))
                if failed is not None:
                    self._events.put((failed, (exc,)))
            else:
                self._events.put((done, (result,)))
            finally:
                if busy:
                    self._events.put((self.app.set_status, (self.t("common.ready"),)))
                self._pending_tasks = max(0, self._pending_tasks - 1)

        threading.Thread(target=worker, name="storyloom-native-task", daemon=True).start()
        self._ensure_drain()

    def post(self, callback: Callable[..., None], *arguments: Any) -> None:
        """Queue a callable for the Tk thread without starting a new worker.

        Safe to call from a worker thread: it only touches the queue. The drain
        loop stays active while a background task is pending (``run_background``),
        so no Tk call is made from the worker.
        """
        self._events.put((callback, arguments))

    def _ensure_drain(self, delay: int = 40) -> None:
        if self._closed or self._after_id is not None:
            return
        with contextlib.suppress(tk.TclError):
            self._after_id = self.after(delay, self._drain)

    def _drain(self) -> None:
        self._after_id = None
        if self._closed:
            return
        processed = 0
        try:
            # Bound each batch so a flood of streamed tokens cannot starve input.
            while processed < 400:
                callback, arguments = self._events.get_nowait()
                processed += 1
                try:
                    callback(*arguments)
                except Exception as exc:  # keep the pump alive after a UI error
                    with contextlib.suppress(Exception):
                        self.app.show_error(str(exc))
        except queue.Empty:
            pass
        if self._closed:
            return
        if self._pending_tasks > 0 or not self._events.empty():
            with contextlib.suppress(tk.TclError):
                self._after_id = self.after(40, self._drain)

    def on_show(self) -> None:
        pass

    def close(self) -> None:
        self._closed = True
        if self._after_id is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(self._after_id)
            self._after_id = None
