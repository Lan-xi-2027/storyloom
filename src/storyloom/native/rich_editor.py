"""Native rich-text editor for article and chapter content.

The widget keeps Tk ``Text`` tags for formatting and serializes them back to the
portable markup defined in :mod:`storyloom.services.richtext`, so every other
feature (AI writing, prompts, the assistant, backups) keeps working on plain
text.
"""

from __future__ import annotations

import contextlib
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import colorchooser, filedialog, ttk
from typing import Any

from storyloom.services.richtext import (
    ImageRun,
    article_image_path,
    is_rich_tag,
    parse_rich,
    sanitize_alt,
    store_article_image,
    tag_markup,
    tag_sort_key,
    text_stats,
)

from .widgets import COLORS, FONT_FAMILY, text_widget

RED = "#d24747"
HIGHLIGHT = "#ffe58f"
SWATCHES: tuple[tuple[str, str], ...] = (
    ("#d24747", "red"),
    ("#b45309", "orange"),
    ("#17864a", "green"),
    ("#2563eb", "blue"),
    ("#6d28d9", "purple"),
    ("#191c36", "ink"),
)
MAX_IMAGE_WIDTH = 720
MAX_IMAGE_HEIGHT = 460
MIN_FONT_SIZE = 9
MAX_FONT_SIZE = 22
DEFAULT_FONT_SIZE = 11


class RichEditor(tk.Frame):
    """Toolbar + text area + statistics + find/replace for rich article content."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        t: Callable[[str], str],
        data_dir: Path,
        height: int = 18,
        on_status: Callable[[str], None] | None = None,
        on_change: Callable[[bool], None] | None = None,
        library_images: Callable[[], list[dict[str, Any]]] | None = None,
    ):
        super().__init__(parent, background=COLORS["surface"])
        self.t = t
        self.data_dir = Path(data_dir)
        self.on_status = on_status
        self.on_change = on_change
        self.library_images = library_images
        self._dirty = False
        self._suppress_modified = False
        self._loading = False
        self._photos: dict[str, Any] = {}
        self._image_markdown: dict[str, str] = {}
        self._image_counter = 0
        self._stats_job: str | None = None
        self._reflow_job: str | None = None
        self._toolbar_width = 0
        self._find_visible = False
        self._font_size = DEFAULT_FONT_SIZE
        self._build(height)
        self._configure_tags()
        self._bind_keys()
        self._update_stats()
        self._update_placeholder()

    # -- construction ---------------------------------------------------------
    def _build(self, height: int) -> None:
        self.toolbar = tk.Frame(
            self,
            background=COLORS["surface_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["line"],
        )
        self.toolbar.pack(fill="x", pady=(0, 8))
        self.toolbar.pack_propagate(False)
        self.toolbar.configure(height=72)
        self._tool_items: list[tk.Widget] = []
        self._build_toolbar()
        self.toolbar.bind("<Configure>", self._on_toolbar_configure)

        self.find_bar = tk.Frame(
            self,
            background=COLORS["surface_soft"],
            highlightthickness=1,
            highlightbackground=COLORS["line"],
            padx=8,
            pady=6,
        )
        self._build_find_bar(self.find_bar)

        self.footer = tk.Frame(self, background=COLORS["surface"])
        self.footer.pack(side="bottom", fill="x", pady=(8, 0))
        self.stats_label = tk.Label(
            self.footer,
            text="",
            background=COLORS["surface"],
            foreground=COLORS["muted"],
            font=(FONT_FAMILY, 9),
        )
        self.stats_label.pack(side="left")
        self.state_label = tk.Label(
            self.footer,
            text="",
            background=COLORS["surface"],
            foreground=COLORS["success"],
            font=(FONT_FAMILY, 9),
        )
        self.state_label.pack(side="left", padx=(12, 0))
        self.zoom_label = tk.Label(
            self.footer,
            text="",
            background=COLORS["surface"],
            foreground=COLORS["muted"],
            font=(FONT_FAMILY, 9),
        )
        self.zoom_label.pack(side="right", padx=(5, 5))
        self._mini_button(self.footer, "A+", lambda: self.change_font_size(1)).pack(side="right")
        self._mini_button(self.footer, "A-", lambda: self.change_font_size(-1)).pack(side="right")

        self.body = tk.Frame(self, background=COLORS["surface"])
        self.body.pack(fill="both", expand=True)
        self.text = text_widget(self.body, height=height)
        self.text.configure(
            exportselection=False,
            font=(FONT_FAMILY, self._font_size),
            wrap="word",
            spacing1=5,
            spacing3=7,
            padx=16,
            pady=14,
        )
        self.scrollbar = ttk.Scrollbar(self.body, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=self.scrollbar.set)
        self.scrollbar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.placeholder = tk.Label(
            self.body,
            text=self.t("editor.placeholder"),
            background=COLORS["surface"],
            foreground=COLORS["subtle"],
            font=(FONT_FAMILY, 10),
            anchor="nw",
            justify="left",
            cursor="xterm",
        )
        self.placeholder.bind("<Button-1>", lambda _event: self.text.focus_set())
        self.text.bind("<<Modified>>", self._on_modified)
        self.text.bind("<FocusIn>", lambda _event: self._update_placeholder())
        self.text.bind("<FocusOut>", lambda _event: self._update_placeholder())

    def _tool_button(
        self,
        parent: tk.Misc,
        text: str,
        command: Callable[[], Any],
        *,
        foreground: str | None = None,
        font_weight: str = "normal",
        width: int | None = None,
    ) -> tk.Button:
        options: dict[str, Any] = {
            "text": text,
            "command": command,
            "bd": 0,
            "relief": "flat",
            "background": COLORS["surface"],
            "activebackground": COLORS["accent_soft"],
            "foreground": foreground or COLORS["ink"],
            "activeforeground": COLORS["accent_ink"],
            "cursor": "hand2",
            "padx": 5,
            "pady": 3,
            "font": (FONT_FAMILY, 9, font_weight),
            "highlightthickness": 1,
            "highlightbackground": COLORS["line"],
            "highlightcolor": COLORS["accent"],
            "disabledforeground": COLORS["subtle"],
        }
        if width is not None:
            options["width"] = width
        return tk.Button(parent, **options)

    def _mini_button(self, parent: tk.Misc, text: str, command: Callable[[], Any]) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bd=0,
            relief="flat",
            background=COLORS["surface"],
            activebackground=COLORS["accent_soft"],
            foreground=COLORS["muted"],
            activeforeground=COLORS["accent_ink"],
            cursor="hand2",
            padx=5,
            pady=1,
            font=(FONT_FAMILY, 8),
            highlightthickness=1,
            highlightbackground=COLORS["line"],
            highlightcolor=COLORS["accent"],
        )

    def _separator(self, parent: tk.Misc) -> tk.Frame:
        return tk.Frame(parent, width=1, height=18, background=COLORS["line"])

    def _small_label(self, parent: tk.Misc, text: str) -> None:
        tk.Label(
            parent,
            text=text,
            background=COLORS["surface_alt"],
            foreground=COLORS["muted"],
            font=(FONT_FAMILY, 8),
        ).pack(side="left", padx=(0, 5))

    def _build_toolbar(self) -> None:
        items = self._tool_items
        items.append(self._tool_button(self.toolbar, "B", self.toggle_bold, font_weight="bold"))
        items.append(self._tool_button(self.toolbar, "I", self.toggle_italic, font_weight="italic"))
        items.append(self._tool_button(self.toolbar, "U", self.toggle_underline))
        items.append(self._separator(self.toolbar))
        colors = tk.Frame(self.toolbar, background=COLORS["surface_alt"])
        self._tool_button(
            colors, self.t("editor.red"), lambda: self.apply_color(RED), foreground=RED
        ).pack(side="left", padx=(0, 3))
        for color, name in SWATCHES[1:5]:
            self._swatch(colors, color, name)
        self._tool_button(colors, self.t("editor.moreColors"), self.choose_color).pack(
            side="left", padx=(3, 0)
        )
        items.append(colors)
        items.append(self._separator(self.toolbar))
        items.append(
            self._tool_button(
                self.toolbar,
                self.t("editor.highlight"),
                self.toggle_highlight,
                foreground=COLORS["warning"],
            )
        )
        items.append(
            self._tool_button(self.toolbar, self.t("editor.clearFormat"), self.clear_format)
        )
        items.append(self._separator(self.toolbar))
        items.append(self._tool_button(self.toolbar, self.t("editor.undo"), self.undo))
        items.append(self._tool_button(self.toolbar, self.t("editor.redo"), self.redo))
        items.append(self._separator(self.toolbar))
        items.append(
            self._tool_button(self.toolbar, "▣ " + self.t("editor.insertImage"), self.choose_image)
        )
        if self.library_images is not None:
            items.append(
                self._tool_button(self.toolbar, self.t("editor.fromLibrary"), self.open_library)
            )
        items.append(self._separator(self.toolbar))
        items.append(self._tool_button(self.toolbar, "⌕ " + self.t("editor.find"), self.show_find))

    def _on_toolbar_configure(self, event: tk.Event) -> None:
        width = int(getattr(event, "width", 0) or 0)
        if width == self._toolbar_width:
            return
        self._toolbar_width = width
        if self._reflow_job is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(self._reflow_job)
        with contextlib.suppress(tk.TclError):
            self._reflow_job = self.after(20, self._layout_toolbar)

    def _layout_toolbar(self) -> None:
        self._reflow_job = None
        if not self.winfo_exists():
            return
        width = self.toolbar.winfo_width() - 16
        if width < 80:
            width = 640
        rows: list[list[tk.Widget]] = []
        row: list[tk.Widget] = []
        used = 0
        for item in self._tool_items:
            required = item.winfo_reqwidth()
            if row and used + 4 + required > width:
                rows.append(row)
                row = []
                used = 0
            row.append(item)
            used += required + 4
        if row:
            rows.append(row)
        y = 6
        for current in rows:
            height = max(item.winfo_reqheight() for item in current)
            x = 8
            for item in current:
                item.place(x=x, y=y + (height - item.winfo_reqheight()) // 2)
                x += item.winfo_reqwidth() + 4
            y += height + 5
        total = y - 5 + 6
        with contextlib.suppress(tk.TclError):
            self.toolbar.configure(height=max(40, total))

    def _swatch(self, parent: tk.Misc, color: str, name: str) -> None:
        canvas = tk.Canvas(
            parent,
            width=18,
            height=18,
            background=COLORS["surface_alt"],
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        canvas.create_rectangle(2, 2, 16, 16, fill=color, outline=COLORS["line_strong"])
        canvas.bind("<Button-1>", lambda _event, value=color: self.apply_color(value))
        canvas.pack(side="left", padx=(0, 3))
        self._swatch_hint(canvas, name)

    def _swatch_hint(self, canvas: tk.Canvas, name: str) -> None:
        del name  # reserved for future tooltips; the colour block is self-explanatory

    def _build_find_bar(self, bar: tk.Frame) -> None:
        self.find_var = tk.StringVar()
        self.replace_var = tk.StringVar()
        top = tk.Frame(bar, background=COLORS["surface_soft"])
        top.pack(fill="x")
        entry = ttk.Entry(top, textvariable=self.find_var, width=18)
        entry.pack(side="left")
        self.find_entry = entry
        self.find_var.trace_add("write", lambda *_args: self._refresh_search_highlights())
        ttk.Button(top, text=self.t("editor.findPrev"), command=lambda: self.find_next(-1)).pack(
            side="left", padx=(5, 0)
        )
        ttk.Button(top, text=self.t("editor.findNext"), command=lambda: self.find_next(1)).pack(
            side="left", padx=(3, 0)
        )
        self.match_label = tk.Label(
            top,
            text="",
            background=COLORS["surface_soft"],
            foreground=COLORS["muted"],
            font=(FONT_FAMILY, 9),
        )
        self.match_label.pack(side="left", padx=(7, 5))
        self._tool_button(top, "✕", self.hide_find).pack(side="right")
        bottom = tk.Frame(bar, background=COLORS["surface_soft"])
        bottom.pack(fill="x", pady=(5, 0))
        ttk.Entry(bottom, textvariable=self.replace_var, width=18).pack(
            side="left", fill="x", expand=True
        )
        ttk.Button(bottom, text=self.t("editor.replace"), command=self.replace_current).pack(
            side="left", padx=(5, 0)
        )
        ttk.Button(bottom, text=self.t("editor.replaceAll"), command=self.replace_all).pack(
            side="left", padx=(3, 0)
        )
        self.find_entry.bind("<Return>", lambda _event: self.find_next(1))
        self.find_entry.bind("<Shift-Return>", lambda _event: self.find_next(-1))
        self.find_entry.bind("<Escape>", lambda _event: self.hide_find())

    def _configure_tags(self) -> None:
        self._apply_font()
        self.text.tag_configure("search_hit", background="#fff1b8")
        self.text.tag_configure("search_current", background="#ffd66b")
        self.text.tag_raise("search_current", "search_hit")
        self.text.tag_raise("sel")

    def _bind_keys(self) -> None:
        self.text.bind("<Control-f>", self._shortcut_find)
        self.text.bind("<Control-b>", self._shortcut(lambda: self.toggle_bold()))
        self.text.bind("<Control-i>", self._shortcut(lambda: self.toggle_italic()))
        self.text.bind("<Control-u>", self._shortcut(lambda: self.toggle_underline()))
        self.text.bind("<Control-z>", lambda _event: self._undo_event())
        self.text.bind("<Control-y>", lambda _event: self._redo_event())
        self.text.bind("<Control-plus>", lambda _event: self._zoom_event(1))
        self.text.bind("<Control-equal>", lambda _event: self._zoom_event(1))
        self.text.bind("<Control-minus>", lambda _event: self._zoom_event(-1))
        self.text.bind("<Control-0>", lambda _event: self._zoom_event(0))
        self.text.bind("<Control-MouseWheel>", self._wheel_zoom)
        self.text.bind("<Control-KP_Add>", lambda _event: self._zoom_event(1))
        self.text.bind("<Control-KP_Subtract>", lambda _event: self._zoom_event(-1))

    @staticmethod
    def _shortcut(action: Callable[[], Any]) -> Callable[[tk.Event], str]:
        def handler(_event: tk.Event) -> str:
            action()
            return "break"

        return handler

    def _shortcut_find(self, _event: tk.Event | None = None) -> str:
        self.show_find()
        return "break"

    def _zoom_event(self, delta: int) -> str:
        if delta == 0:
            self.set_font_size(DEFAULT_FONT_SIZE)
        else:
            self.change_font_size(delta)
        return "break"

    def _wheel_zoom(self, event: tk.Event) -> str:
        self.change_font_size(1 if event.delta > 0 else -1)
        return "break"

    def _undo_event(self) -> str:
        self.undo()
        return "break"

    def _redo_event(self) -> str:
        self.redo()
        return "break"

    # -- loading / persistence -------------------------------------------------
    def load(self, content: str) -> None:
        self._loading = True
        self._suppress_modified = True
        try:
            self.text.configure(undo=False)
            self.text.delete("1.0", "end")
            self._photos.clear()
            self._image_markdown.clear()
            self._image_counter = 0
            for run in parse_rich(content or ""):
                if isinstance(run, ImageRun):
                    self._insert_loaded_image(run)
                else:
                    tags = tuple(tag for tag in run.tags if is_rich_tag(tag))
                    for tag in tags:
                        self._ensure_rich_tag(tag)
                    self.text.insert("end-1c", run.text, tags)
        finally:
            self.text.configure(undo=True)
            self.text.edit_reset()
            self.text.edit_modified(False)
            self._suppress_modified = False
            self._loading = False
        self._set_dirty(False)
        self._update_stats()
        self._update_placeholder()
        self.hide_find()

    def dump_content(self) -> str:
        """Serialize the current editor content to portable rich markup."""
        events = self.text.dump("1.0", "end-1c", text=True, tag=True, image=True)
        active: set[str] = set()
        stack: list[str] = []
        parts: list[str] = []

        def reconcile() -> None:
            desired = sorted((tag for tag in active if is_rich_tag(tag)), key=tag_sort_key)
            common = 0
            while (
                common < len(stack) and common < len(desired) and stack[common] == desired[common]
            ):
                common += 1
            for tag in reversed(stack[common:]):
                parts.append(tag_markup(tag)[1])
            for tag in desired[common:]:
                parts.append(tag_markup(tag)[0])
            stack[:] = desired

        for key, value, _index in events:
            if key == "tagon":
                if is_rich_tag(value):
                    active.add(value)
            elif key == "tagoff":
                if is_rich_tag(value):
                    active.discard(value)
            elif key == "text":
                reconcile()
                parts.append(value)
            elif key == "image":
                reconcile()
                markdown = self._image_markdown.get(value)
                if markdown:
                    parts.append(markdown)
        for tag in reversed(stack):
            parts.append(tag_markup(tag)[1])
        return "".join(parts)

    def plain_content(self) -> str:
        """The content as readable text without formatting tags or images."""
        from storyloom.services.richtext import plain_text

        return plain_text(self.dump_content())

    @property
    def dirty(self) -> bool:
        return self._dirty

    def mark_saved(self) -> None:
        self._set_dirty(False)

    def mark_dirty(self) -> None:
        """Mark the content as changed after an edit outside the text widget."""
        self._set_dirty(True)

    def _set_dirty(self, value: bool) -> None:
        value = bool(value)
        changed = self._dirty != value
        self._dirty = value
        if changed and hasattr(self, "state_label"):
            self.state_label.configure(
                text=self.t("editor.unsaved") if value else self.t("editor.saved"),
                foreground=COLORS["warning"] if value else COLORS["success"],
            )
        # Notify on every edit (not only on the dirty flip) so the owner can
        # reset its autosave debounce timer after keystrokes and title edits.
        if self.on_change is not None:
            self.on_change(value)

    # -- tag helpers -----------------------------------------------------------
    def _ensure_rich_tag(self, tag: str) -> None:
        if tag == "bold":
            self.text.tag_configure("bold", font=(FONT_FAMILY, self._font_size, "bold"))
        elif tag == "italic":
            self.text.tag_configure("italic", font=(FONT_FAMILY, self._font_size, "italic"))
        elif tag == "underline":
            self.text.tag_configure("underline", underline=True)
        elif tag.startswith("color_"):
            self.text.tag_configure(tag, foreground="#" + tag[6:])
        elif tag.startswith("mark_"):
            self.text.tag_configure(tag, background="#" + tag[5:])
        else:
            return
        if hasattr(self, "text") and "search_hit" in self.text.tag_names():
            with contextlib.suppress(tk.TclError):
                self.text.tag_lower(tag, "search_hit")
        with contextlib.suppress(tk.TclError):
            self.text.tag_raise("sel")

    def _apply_font(self) -> None:
        size = self._font_size
        self.text.configure(font=(FONT_FAMILY, size))
        self.text.tag_configure("bold", font=(FONT_FAMILY, size, "bold"))
        self.text.tag_configure("italic", font=(FONT_FAMILY, size, "italic"))
        if getattr(self, "zoom_label", None) is not None:
            self.zoom_label.configure(text=self.t("editor.zoom").format(size=size))

    def change_font_size(self, delta: int) -> None:
        self.set_font_size(self._font_size + delta)

    def set_font_size(self, size: int) -> None:
        size = max(MIN_FONT_SIZE, min(MAX_FONT_SIZE, size))
        if size == self._font_size:
            return
        self._font_size = size
        self._apply_font()

    # -- formatting ------------------------------------------------------------
    def _selection(self) -> tuple[str, str] | None:
        ranges = self.text.tag_ranges("sel")
        if len(ranges) >= 2:
            return str(ranges[0]), str(ranges[1])
        return None

    def _require_selection(self) -> tuple[str, str] | None:
        selection = self._selection()
        if selection is None:
            self._notify(self.t("editor.selectFirst"))
        return selection

    def _notify(self, message: str) -> None:
        if self.on_status is not None:
            self.on_status(message)

    def _touch(self) -> None:
        self._set_dirty(True)
        self._update_stats()
        self._update_placeholder()

    def _toggle_simple_tag(self, tag: str) -> None:
        selection = self._require_selection()
        if selection is None:
            return
        start, end = selection
        names = self.text.tag_names(start)
        if tag in names:
            self.text.tag_remove(tag, start, end)
        else:
            self._ensure_rich_tag(tag)
            self.text.tag_add(tag, start, end)
        self.text.focus_set()
        self._touch()

    def toggle_bold(self) -> None:
        self._toggle_simple_tag("bold")

    def toggle_italic(self) -> None:
        self._toggle_simple_tag("italic")

    def toggle_underline(self) -> None:
        self._toggle_simple_tag("underline")

    def apply_color(self, color: str) -> None:
        self._apply_span("color", color)

    def toggle_highlight(self) -> None:
        selection = self._require_selection()
        if selection is None:
            return
        start, end = selection
        self._apply_span("mark", HIGHLIGHT, selection=(start, end))

    def _apply_span(
        self, kind: str, color: str, *, selection: tuple[str, str] | None = None
    ) -> None:
        selected = selection or self._require_selection()
        if selected is None:
            return
        start, end = selected
        normalized = color.strip().lower()
        if not (normalized.startswith("#") and len(normalized) == 7):
            return
        prefix = "color_" if kind == "color" else "mark_"
        for existing in self.text.tag_names():
            if existing.startswith(prefix):
                self.text.tag_remove(existing, start, end)
        tag = prefix + normalized[1:]
        self._ensure_rich_tag(tag)
        self.text.tag_add(tag, start, end)
        self.text.focus_set()
        self._touch()

    def clear_format(self) -> None:
        selection = self._require_selection()
        if selection is None:
            return
        start, end = selection
        for tag in self.text.tag_names():
            if is_rich_tag(tag):
                self.text.tag_remove(tag, start, end)
        self.text.focus_set()
        self._touch()

    def choose_color(self) -> None:
        _rgb, value = colorchooser.askcolor(title=self.t("editor.colorLabel"), parent=self)
        if value:
            self.apply_color(str(value))

    # -- images -----------------------------------------------------------------
    def choose_image(self) -> None:
        filename = filedialog.askopenfilename(
            parent=self,
            title=self.t("editor.insertImage"),
            filetypes=[
                (self.t("editor.imagePick"), "*.png *.jpg *.jpeg *.webp *.gif *.bmp"),
                ("All files", "*.*"),
            ],
        )
        if filename:
            self.insert_image_file(filename)

    def insert_image_file(self, source: str | Path) -> bool:
        try:
            relative = store_article_image(self.data_dir, source)
        except (OSError, ValueError) as exc:
            self._notify(self.t("editor.imageFail").format(error=exc))
            return False
        return self.insert_image_reference(relative, alt=Path(source).stem)

    def insert_image_reference(self, relative: str, *, alt: str = "") -> bool:
        path = article_image_path(self.data_dir, relative)
        if path is None:
            self._notify(self.t("editor.imageFail").format(error=self.t("editor.imageMissing")))
            return False
        photo = self._make_photo(path)
        if photo is None:
            self._notify(self.t("editor.imageFail").format(error=self.t("editor.imageMissing")))
            return False
        self._image_counter += 1
        name = f"sl_image_{self._image_counter}"
        index = self.text.index("insert")
        before = self.text.get(f"{index} -1c", index) if index != "1.0" else ""
        if before and before != "\n":
            self.text.insert(index, "\n")
            index = self.text.index("insert")
        self.text.image_create(index, image=photo, name=name, align="center", padx=4, pady=6)
        self._photos[name] = photo
        cleaned = sanitize_alt(alt)
        self._image_markdown[name] = f"![{cleaned}]({relative})"
        after = self.text.index(f"{index} + 1c")
        self.text.insert(after, "\n")
        self.text.mark_set("insert", f"{after} + 1c")
        self.text.see("insert")
        self.text.focus_set()
        self._notify(self.t("editor.imageInserted"))
        self._touch()
        return True

    def open_library(self) -> None:
        if self.library_images is None:
            return
        records: list[dict[str, Any]] = []
        for record in self.library_images():
            relative = str(record.get("path") or "")
            if relative and article_image_path(self.data_dir, relative) is not None:
                records.append(record)
        dialog = tk.Toplevel(self)
        dialog.title(self.t("editor.imageDialogTitle"))
        dialog.configure(background=COLORS["surface"])
        dialog.transient(self.winfo_toplevel())
        dialog.geometry("520x440")
        dialog.minsize(420, 340)
        header = tk.Frame(dialog, background=COLORS["surface"])
        header.pack(fill="x", padx=14, pady=(12, 6))
        tk.Label(
            header,
            text=self.t("editor.imageDialogHint"),
            background=COLORS["surface"],
            foreground=COLORS["muted"],
            font=(FONT_FAMILY, 9),
        ).pack(side="left")
        if not records:
            tk.Label(
                dialog,
                text=self.t("editor.imageDialogEmpty"),
                background=COLORS["surface"],
                foreground=COLORS["muted"],
                font=(FONT_FAMILY, 10),
            ).pack(expand=True)
            ttk.Button(dialog, text=self.t("common.close"), command=dialog.destroy).pack(
                pady=(0, 14)
            )
            dialog.grab_set()
            return
        list_frame = tk.Frame(dialog, background=COLORS["surface"])
        list_frame.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical")
        listbox = tk.Listbox(
            list_frame,
            activestyle="none",
            relief="flat",
            borderwidth=0,
            highlightthickness=1,
            highlightbackground=COLORS["line"],
            highlightcolor=COLORS["accent"],
            background=COLORS["surface"],
            foreground=COLORS["ink"],
            selectbackground=COLORS["selection"],
            selectforeground=COLORS["selection_ink"],
            font=(FONT_FAMILY, 10),
            yscrollcommand=scrollbar.set,
            exportselection=False,
        )
        scrollbar.configure(command=listbox.yview)
        scrollbar.pack(side="right", fill="y")
        listbox.pack(side="left", fill="both", expand=True)
        for record in records:
            listbox.insert(
                "end",
                f"#{record.get('id', '')}  {record.get('width', '')}x{record.get('height', '')}  "
                f"{Path(str(record.get('path') or '')).name}",
            )
        if records:
            listbox.selection_set(0)
        actions = tk.Frame(dialog, background=COLORS["surface"])
        actions.pack(fill="x", padx=14, pady=(0, 12))

        def insert_selected() -> None:
            selection = listbox.curselection()
            if not selection:
                return
            record = records[selection[0]]
            relative = str(record.get("path") or "")
            dialog.destroy()
            self.insert_image_reference(
                relative, alt=f"{self.t('nav.images')} {record.get('id', '')}".strip()
            )

        listbox.bind("<Double-1>", lambda _event: insert_selected())
        ttk.Button(actions, text=self.t("common.cancel"), command=dialog.destroy).pack(side="right")
        ttk.Button(
            actions,
            text=self.t("editor.insertImage"),
            style="Accent.TButton",
            command=insert_selected,
        ).pack(side="right", padx=(0, 8))
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.grab_set()

    def _make_photo(self, path: Path) -> Any:
        try:
            from PIL import Image, ImageTk

            with Image.open(path) as source:
                source.load()
                mode = "RGBA" if source.mode in ("RGBA", "LA", "P") else "RGB"
                image = source.convert(mode)
                width, height = image.size
                if width <= 0 or height <= 0:
                    return None
                available = self.text.winfo_width() - 90
                max_width = min(MAX_IMAGE_WIDTH, max(320, available if available > 50 else 640))
                scale = min(1.0, max_width / width, MAX_IMAGE_HEIGHT / height)
                if scale < 0.999:
                    image = image.resize(
                        (max(1, round(width * scale)), max(1, round(height * scale))),
                        Image.LANCZOS,
                    )
                return ImageTk.PhotoImage(image, master=self.text)
        except Exception:
            return None

    def _insert_loaded_image(self, run: ImageRun) -> None:
        path = article_image_path(self.data_dir, run.path)
        literal = f"![{run.alt}]({run.path})"
        if path is None:
            self.text.insert("end-1c", literal)
            return
        photo = self._make_photo(path)
        if photo is None:
            self.text.insert("end-1c", literal)
            return
        self._image_counter += 1
        name = f"sl_image_{self._image_counter}"
        self.text.image_create("end-1c", image=photo, name=name, align="center", padx=4, pady=6)
        self._photos[name] = photo
        self._image_markdown[name] = literal

    # -- find & replace ----------------------------------------------------------
    def show_find(self) -> None:
        if not self._find_visible:
            self.find_bar.pack(fill="x", pady=(0, 8), before=self.body)
            self._find_visible = True
        self.find_entry.focus_set()
        self.find_entry.select_range(0, "end")
        self._refresh_search_highlights()

    def hide_find(self) -> None:
        if not self._find_visible:
            return
        self.find_bar.pack_forget()
        self._find_visible = False
        self.text.tag_remove("search_hit", "1.0", "end")
        self.text.tag_remove("search_current", "1.0", "end")
        with contextlib.suppress(tk.TclError):
            self.text.focus_set()

    def _matches(self) -> list[tuple[str, str]]:
        query = self.find_var.get()
        if not query:
            return []
        matches: list[tuple[str, str]] = []
        start = "1.0"
        while len(matches) < 5000:
            hit = self.text.search(query, start, stopindex="end", nocase=True)
            if not hit:
                break
            end = f"{hit}+{len(query)}c"
            matches.append((hit, end))
            start = f"{hit}+1c"
            if self.text.compare(start, ">=", "end"):
                break
        return matches

    def _refresh_search_highlights(self) -> None:
        self.text.tag_remove("search_hit", "1.0", "end")
        matches = self._matches()
        for start, end in matches:
            self.text.tag_add("search_hit", start, end)
        if not matches:
            message = self.t("editor.noMatches") if self.find_var.get() else ""
            self.match_label.configure(text=message)
            self.text.tag_remove("search_current", "1.0", "end")
            return
        self.match_label.configure(
            text=self.t("editor.findCount").format(current="-", total=len(matches))
        )
        self.text.tag_remove("search_current", "1.0", "end")

    def find_next(self, direction: int = 1) -> None:
        query = self.find_var.get()
        if not query:
            return
        self._refresh_search_highlights()
        matches = self._matches()
        if not matches:
            self._notify(self.t("editor.noMatches"))
            return
        anchor = self.text.index("insert")
        chosen: tuple[str, str] | None = None
        if direction > 0:
            for start, end in matches:
                if self.text.compare(start, ">=", anchor):
                    chosen = (start, end)
                    break
            if chosen is None:
                chosen = matches[0]
        else:
            for start, end in reversed(matches):
                if self.text.compare(end, "<=", anchor):
                    chosen = (start, end)
                    break
            if chosen is None:
                chosen = matches[-1]
        start, end = chosen
        self.text.tag_remove("sel", "1.0", "end")
        self.text.tag_add("sel", start, end)
        self.text.mark_set("insert", end if direction > 0 else start)
        self.text.see(start)
        index = next((position + 1 for position, item in enumerate(matches) if item == chosen), 0)
        self.match_label.configure(
            text=self.t("editor.findCount").format(current=index, total=len(matches))
        )
        self.text.tag_remove("search_current", "1.0", "end")
        self.text.tag_add("search_current", start, end)

    def replace_current(self) -> None:
        query = self.find_var.get()
        if not query:
            return
        replacement = self.replace_var.get()
        selection = self._selection()
        if selection and self.text.get(*selection) == query:
            start, end = selection
            tags = tuple(tag for tag in self.text.tag_names(start) if is_rich_tag(tag))
            self.text.delete(start, end)
            self.text.insert(start, replacement, tags)
            self.text.mark_set("insert", f"{start}+{len(replacement)}c")
            self._refresh_search_highlights()
            self._touch()
            self.find_next(1)
            return
        self.find_next(1)

    def replace_all(self) -> None:
        query = self.find_var.get()
        if not query:
            return
        replacement = self.replace_var.get()
        count = 0
        start = "1.0"
        while count < 20000:
            hit = self.text.search(query, start, stopindex="end", nocase=True)
            if not hit:
                break
            end = f"{hit}+{len(query)}c"
            tags = tuple(tag for tag in self.text.tag_names(hit) if is_rich_tag(tag))
            self.text.delete(hit, end)
            self.text.insert(hit, replacement, tags)
            start = f"{hit}+{len(replacement)}c"
            count += 1
        self._refresh_search_highlights()
        if count:
            self._touch()
        self._notify(self.t("editor.replaced").format(count=count))

    # -- statistics / state ------------------------------------------------------
    def _on_modified(self, _event: tk.Event | None = None) -> None:
        if self._suppress_modified or self._loading:
            return
        if not self.text.edit_modified():
            return
        self.text.edit_modified(False)
        self._set_dirty(True)
        self._schedule_stats()
        self._update_placeholder()

    def _schedule_stats(self) -> None:
        if self._stats_job is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(self._stats_job)
        with contextlib.suppress(tk.TclError):
            self._stats_job = self.after(180, self._update_stats)

    def _update_stats(self) -> None:
        self._stats_job = None
        if not self.winfo_exists():
            return
        markup = self.dump_content()
        stats = text_stats(markup)
        text = self.t("editor.stats").format(words=stats["words"], chars=stats["chars"])
        if stats["images"]:
            text += self.t("editor.statsImages").format(count=stats["images"])
        self.stats_label.configure(text=text)
        if getattr(self, "zoom_label", None) is not None:
            self.zoom_label.configure(text=self.t("editor.zoom").format(size=self._font_size))

    def _update_placeholder(self) -> None:
        if not self.winfo_exists():
            return
        empty = self.text.compare("1.0", "==", "end-1c") and not self.text.image_names()
        focused = self.focus_get() == self.text
        if empty and not focused:
            self.placeholder.place(in_=self.text, x=18, y=16, anchor="nw")
        else:
            self.placeholder.place_forget()

    def undo(self) -> None:
        try:
            self.text.edit_undo()
        except tk.TclError:
            return
        self._touch()

    def redo(self) -> None:
        try:
            self.text.edit_redo()
        except tk.TclError:
            return
        self._touch()

    def close(self) -> None:
        if self._stats_job is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(self._stats_job)
            self._stats_job = None
        if self._reflow_job is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(self._reflow_job)
            self._reflow_job = None

    def focus_editor(self) -> None:
        self.text.focus_set()
