"""AI outfit-setting dialog for the native character workspace.

The dialog lets the user pick character reference images (up to six), optionally
look things up online, and add extra instructions. Generation runs through
``page.run_background`` so every widget update stays on the Tk thread.
"""

from __future__ import annotations

import contextlib
import os
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from storyloom.services.outfit import OUTFIT_FIELD_LIMIT as OUTFIT_TEXT_LIMIT

from .widgets import (
    COLORS,
    FONT_FAMILY,
    ScrollableFrame,
    get_text,
    section_title,
    set_text,
    text_widget,
)

MAX_IMAGES = 6
MAX_HINT = 500
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")
IMAGE_PATTERNS = " ".join(f"*{ext}" for ext in IMAGE_EXTENSIONS)
STAGE_KEYS = {
    "images": "characters.outfitStageImages",
    "queries": "characters.outfitStageQueries",
    "search": "characters.outfitStageSearch",
    "writing": "characters.outfitStageWriting",
}


def open_outfit_dialog(page: Any, character: dict[str, Any] | None = None) -> OutfitDialog:
    """Create and show the modal outfit dialog without blocking the caller."""
    data = dict(character) if character is not None else dict(page.candidate())
    return OutfitDialog(page, data)


def _center_over(window: tk.Misc, parent: tk.Misc, width: int, height: int) -> None:
    """Size ``window`` and center it over the parent toplevel, within the screen."""
    with contextlib.suppress(tk.TclError):
        window.update_idletasks()
        top = parent.winfo_toplevel()
        screen_w = window.winfo_screenwidth()
        screen_h = window.winfo_screenheight()
        width = min(width, max(360, screen_w - 60))
        height = min(height, max(300, screen_h - 120))
        parent_w = top.winfo_width()
        parent_h = top.winfo_height()
        if parent_w <= 1 or parent_h <= 1:
            x = max(0, (screen_w - width) // 2)
            y = max(0, (screen_h - height) // 2)
        else:
            x = top.winfo_rootx() + max(0, (parent_w - width) // 2)
            y = top.winfo_rooty() + max(0, (parent_h - height) // 2)
        x = max(0, min(x, screen_w - width))
        y = max(0, min(y, screen_h - height - 80))
        window.geometry(f"{width}x{height}+{x}+{y}")


class OutfitDialog:
    """Modal, non-blocking dialog that drafts an outfit setting for one character."""

    def __init__(self, page: Any, character: dict[str, Any]):
        self.page = page
        self.character = dict(character or {})
        self.window = tk.Toplevel(page)
        self._closed = False
        self._busy = False
        self._images: list[str] = []
        self._result: dict[str, Any] | None = None
        self._wrap_labels: list[ttk.Label] = []
        self._build()
        self._refresh_counter()
        self._refresh_controls()
        _center_over(self.window, page, 700, 660)
        self.window.minsize(560, 460)
        self.window.protocol("WM_DELETE_WINDOW", self._close)
        self.window.bind("<Escape>", self._on_escape)
        self.window.bind("<Configure>", self._on_resize)
        self.window.transient(page.winfo_toplevel())
        with contextlib.suppress(tk.TclError):
            self.window.grab_set()

    # -- helpers -----------------------------------------------------------------
    def _t(self, key: str) -> str:
        return self.page.t(key)

    def _demo_mode(self) -> bool:
        try:
            config = self.page.runtime.config
            return bool(config.app.demo_mode) or str(config.llm.provider) == "demo"
        except AttributeError:
            return False

    def _alive(self) -> bool:
        if self._closed:
            return False
        try:
            return bool(self.window.winfo_exists())
        except tk.TclError:
            return False

    def _wrap_label(
        self, parent: tk.Misc, text: str = "", *, style: str = "CardMuted.TLabel"
    ) -> ttk.Label:
        label = ttk.Label(
            parent,
            text=text,
            style=style,
            wraplength=600,
            justify="left",
        )
        self._wrap_labels.append(label)
        return label

    # -- layout ------------------------------------------------------------------
    def _build(self) -> None:
        window = self.window
        window.title(self._t("characters.outfitAi"))
        window.configure(background=COLORS["surface"])
        window.resizable(True, True)

        actions = tk.Frame(window, background=COLORS["surface"])
        actions.pack(side="bottom", fill="x", padx=16, pady=12)
        self.close_button = ttk.Button(actions, text=self._t("common.close"), command=self._close)
        self.close_button.pack(side="right")
        self.start_button = ttk.Button(
            actions,
            text=self._t("characters.outfitStart"),
            style="Accent.TButton",
            command=self._start,
        )
        self.start_button.pack(side="right", padx=(0, 8))

        self.scroll = ScrollableFrame(window, background=COLORS["surface"])
        self.scroll.pack(fill="both", expand=True, padx=(0, 0), pady=(10, 0))
        body = self.scroll.inner

        header = tk.Frame(body, background=COLORS["surface"])
        header.pack(fill="x", padx=16)
        section_title(header, self._t("characters.outfitAi")).pack(anchor="w")
        self._wrap_label(header, self._t("characters.outfitIntro")).pack(anchor="w", pady=(6, 4))
        name = str(self.character.get("name") or "").strip() or "—"
        role = str(self.character.get("role") or "").strip()
        if role:
            target = self._t("characters.outfitFor").format(name=name, role=role)
        else:
            target = self._t("characters.outfitForNameOnly").format(name=name)
        self.target_label = self._wrap_label(header, target, style="CardLabel.TLabel")
        self.target_label.pack(anchor="w")

        # Reference images ------------------------------------------------------
        images_head = tk.Frame(body, background=COLORS["surface"])
        images_head.pack(fill="x", padx=16, pady=(12, 4))
        section_title(images_head, self._t("characters.outfitImages")).pack(side="left")
        self.count_label = ttk.Label(images_head, text="", style="CardMuted.TLabel")
        self.count_label.pack(side="right")

        list_frame = tk.Frame(body, background=COLORS["surface"])
        list_frame.pack(fill="x", padx=16)
        list_scroll = ttk.Scrollbar(list_frame, orient="vertical")
        self.image_list = tk.Listbox(
            list_frame,
            height=3,
            selectmode="extended",
            exportselection=False,
            yscrollcommand=list_scroll.set,
            font=(FONT_FAMILY, 10),
            relief="flat",
            borderwidth=0,
            highlightthickness=1,
            highlightbackground=COLORS["line"],
            highlightcolor=COLORS["accent"],
            background=COLORS["surface_alt"],
            foreground=COLORS["ink"],
            selectbackground=COLORS["selection"],
            selectforeground=COLORS["selection_ink"],
            activestyle="none",
        )
        list_scroll.configure(command=self.image_list.yview)
        list_scroll.pack(side="right", fill="y")
        self.image_list.pack(side="left", fill="both", expand=True)

        image_actions = tk.Frame(body, background=COLORS["surface"])
        image_actions.pack(fill="x", padx=16, pady=(6, 0))
        self.add_button = ttk.Button(
            image_actions,
            text=self._t("characters.outfitAddImages"),
            command=self._add_images,
        )
        self.add_button.pack(side="left")
        self.remove_button = ttk.Button(
            image_actions,
            text=self._t("characters.outfitRemoveSelected"),
            command=self._remove_selected,
        )
        self.remove_button.pack(side="left", padx=(6, 0))
        self.clear_button = ttk.Button(
            image_actions,
            text=self._t("characters.outfitClear"),
            command=self._clear_images,
        )
        self.clear_button.pack(side="left", padx=(6, 0))
        self._wrap_label(image_actions, self._t("characters.outfitImagesHint")).pack(
            side="left", padx=(10, 0)
        )

        # Options ---------------------------------------------------------------
        options = tk.Frame(body, background=COLORS["surface"])
        options.pack(fill="x", padx=16, pady=(12, 0))
        self.use_web = tk.BooleanVar(value=True)
        demo_mode = self._demo_mode()
        self.web_check = ttk.Checkbutton(
            options,
            text=self._t("characters.outfitUseWebDemo" if demo_mode else "characters.outfitUseWeb"),
            variable=self.use_web,
        )
        self.web_check.pack(anchor="w")
        if demo_mode:
            self.web_check.state(["disabled"])

        hint_row = tk.Frame(body, background=COLORS["surface"])
        hint_row.pack(fill="x", padx=16, pady=(8, 0))
        ttk.Label(hint_row, text=self._t("characters.outfitExtra"), style="CardLabel.TLabel").pack(
            anchor="w"
        )
        self.hint_entry = ttk.Entry(hint_row)
        self.hint_entry.pack(fill="x", pady=(4, 0))
        self._wrap_label(hint_row, self._t("characters.outfitExtraHint")).pack(
            anchor="w", pady=(2, 0)
        )

        self.status_label = self._wrap_label(body, self._t("characters.outfitStatusIdle"))
        self.status_label.pack(anchor="w", padx=16, pady=(10, 0))

        # Result area (packed in the scroll body only after a successful run) ----
        self.result_frame = tk.Frame(body, background=COLORS["surface"])
        result_head = tk.Frame(self.result_frame, background=COLORS["surface"])
        result_head.pack(fill="x", pady=(12, 4))
        section_title(result_head, self._t("characters.outfitResultTitle")).pack(side="left")
        text_holder = tk.Frame(self.result_frame, background=COLORS["surface"])
        text_holder.pack(fill="both", expand=True)
        result_scroll = ttk.Scrollbar(text_holder, orient="vertical")
        self.result_text = text_widget(text_holder, height=8)
        result_scroll.configure(command=self.result_text.yview)
        self.result_text.configure(yscrollcommand=result_scroll.set)
        result_scroll.pack(side="right", fill="y")
        self.result_text.pack(side="left", fill="both", expand=True)
        self.result_note = self._wrap_label(self.result_frame, "")
        self.result_note.pack(anchor="w", pady=(6, 0))
        result_actions = tk.Frame(self.result_frame, background=COLORS["surface"])
        result_actions.pack(fill="x", pady=(8, 0))
        self.lookups_button = ttk.Button(
            result_actions,
            text=self._t("characters.outfitLookups"),
            command=self._open_lookups,
        )
        self.lookups_button.pack(side="left")
        self.apply_button = ttk.Button(
            result_actions,
            text=self._t("characters.outfitApply"),
            style="Accent.TButton",
            command=self._apply,
        )
        self.apply_button.pack(side="right")
        # Reserve a little bottom padding inside the scroll area.
        tk.Frame(body, height=10, background=COLORS["surface"]).pack(fill="x")

    # -- widget state ------------------------------------------------------------
    @staticmethod
    def _set_state(widget: tk.Misc, enabled: bool) -> None:
        with contextlib.suppress(tk.TclError):
            if enabled:
                widget.state(["!disabled"])  # type: ignore[attr-defined]
            else:
                widget.state(["disabled"])  # type: ignore[attr-defined]

    def _refresh_controls(self) -> None:
        if not self._alive():
            return
        busy = self._busy
        for widget in (
            self.start_button,
            self.close_button,
            self.add_button,
            self.remove_button,
            self.clear_button,
        ):
            self._set_state(widget, not busy)
        self._set_state(self.hint_entry, not busy)
        if not self._demo_mode():
            self._set_state(self.web_check, not busy)
        self._set_state(self.apply_button, self._result is not None and not busy)
        lookups = bool(self._result and (self._result.get("lookups") or []))
        self._set_state(self.lookups_button, lookups and not busy)

    def _refresh_counter(self) -> None:
        if not self._alive():
            return
        with contextlib.suppress(tk.TclError):
            self.image_list.delete(0, "end")
            for index, path in enumerate(self._images, start=1):
                self.image_list.insert("end", f"{index}. {os.path.basename(path)}")
            self.count_label.configure(
                text=self._t("characters.outfitCount").format(
                    count=len(self._images), max=MAX_IMAGES
                )
            )

    def _set_status(self, text: str) -> None:
        if not self._alive():
            return
        with contextlib.suppress(tk.TclError):
            self.status_label.configure(text=text)
            self.scroll.refresh()

    # -- reference images --------------------------------------------------------
    def _add_images(self) -> None:
        if self._busy or not self._alive():
            return
        if len(self._images) >= MAX_IMAGES:
            messagebox.showwarning(
                self._t("characters.outfitAi"),
                self._t("characters.outfitLimitReached").format(max=MAX_IMAGES),
                parent=self.window,
            )
            return
        options: dict[str, Any] = {
            "parent": self.window,
            "title": self._t("characters.outfitAddImages"),
            "filetypes": [
                (self._t("characters.outfitImageFilter"), IMAGE_PATTERNS),
                ("All files", "*.*"),
            ],
        }
        last_dir = getattr(self.page, "_outfit_image_dir", None)
        if last_dir and os.path.isdir(last_dir):
            options["initialdir"] = last_dir
        picked = filedialog.askopenfilenames(**options)
        if not picked:
            return
        first_dir = str(Path(picked[0]).parent)
        with contextlib.suppress(Exception):
            self.page._outfit_image_dir = first_dir
        existing = {os.path.normcase(os.path.abspath(path)) for path in self._images}
        fresh: list[str] = []
        skipped = 0
        for raw in picked:
            path = os.path.abspath(str(raw))
            if os.path.splitext(path)[1].lower() not in IMAGE_EXTENSIONS:
                skipped += 1
                continue
            key = os.path.normcase(path)
            if key in existing:
                skipped += 1
                continue
            existing.add(key)
            fresh.append(path)
        if not fresh:
            messagebox.showinfo(
                self._t("characters.outfitAi"),
                self._t("characters.outfitDuplicate"),
                parent=self.window,
            )
            return
        room = max(0, MAX_IMAGES - len(self._images))
        overflow = len(fresh) > room
        added = fresh[:room]
        self._images.extend(added)
        self._refresh_counter()
        if overflow:
            messagebox.showwarning(
                self._t("characters.outfitAi"),
                self._t("characters.outfitTooMany").format(max=MAX_IMAGES, added=len(added)),
                parent=self.window,
            )
        elif skipped:
            self._set_status(self._t("characters.outfitSkipped").format(count=skipped))

    def _remove_selected(self) -> None:
        if self._busy or not self._alive():
            return
        for index in reversed(self.image_list.curselection()):
            if 0 <= index < len(self._images):
                del self._images[index]
        self._refresh_counter()

    def _clear_images(self) -> None:
        if self._busy or not self._alive():
            return
        self._images.clear()
        self._refresh_counter()

    # -- generation --------------------------------------------------------------
    def _start(self) -> None:
        if self._busy or self._closed or not self._alive():
            return
        generate = getattr(self.page.runtime, "generate_outfit", None)
        if not callable(generate):
            self.page.app.show_error(self._t("characters.outfitUnavailable"))
            return
        hint = self.hint_entry.get().strip()[:MAX_HINT]
        images = list(self._images)
        use_web = bool(self.use_web.get()) and not self._demo_mode()
        character = dict(self.page.candidate())
        self._busy = True
        self._refresh_controls()
        self._set_status(self._t("characters.outfitStatusBusy"))

        def progress(stage: str) -> None:
            # Called from the worker thread: never touch Tk widgets directly.
            with contextlib.suppress(Exception):
                self.page.post(self._on_stage, str(stage))

        def work() -> dict[str, Any]:
            try:
                result = generate(
                    character,
                    images,
                    use_web=use_web,
                    hint=hint,
                    progress=progress,
                )
            except Exception as exc:
                return {"ok": False, "error": str(exc) or exc.__class__.__name__}
            return {"ok": True, "result": result if isinstance(result, dict) else {}}

        def done(payload: dict[str, Any]) -> None:
            self._busy = False
            if not self._alive():
                return
            if not payload.get("ok"):
                self._refresh_controls()
                self._set_status(self._t("characters.outfitStatusFailed"))
                self.page.app.show_error(
                    payload.get("error") or self._t("characters.outfitErrorGeneric")
                )
                return
            self._show_result(payload.get("result") or {})
            self._refresh_controls()

        self.page.run_background(work, done)

    def _on_stage(self, stage: str) -> None:
        if self._closed or not self._busy or not self._alive():
            return
        key = STAGE_KEYS.get(stage)
        text = self._t(key) if key else self._t("characters.outfitStatusBusy")
        self._set_status(text)

    def _show_result(self, result: dict[str, Any]) -> None:
        if not self._alive():
            return
        self._result = dict(result)
        outfit = str(result.get("outfit") or "").strip()
        if not self.result_frame.winfo_ismapped():
            self.result_frame.pack(fill="both", expand=True, padx=16, pady=(0, 0))
        with contextlib.suppress(tk.TclError):
            set_text(self.result_text, outfit)
        lines: list[str] = []
        uncertainties = [
            str(item).strip() for item in (result.get("uncertainties") or []) if str(item).strip()
        ]
        if uncertainties:
            bullets = "\n".join(f"• {item}" for item in uncertainties)
            lines.append(self._t("characters.outfitUncertainties").format(items=bullets))
        image_notes = str(result.get("image_notes") or "").strip()
        if image_notes:
            lines.append(self._t("characters.outfitImageNotes").format(notes=image_notes))
        with contextlib.suppress(tk.TclError):
            self.result_note.configure(text="\n".join(lines))
            self.start_button.configure(text=self._t("characters.outfitRegenerate"))
        self._set_status(
            self._t("characters.outfitStatusDone")
            if outfit
            else self._t("characters.outfitNoResult")
        )
        self.scroll.refresh()
        with contextlib.suppress(tk.TclError):
            self.window.after_idle(self._scroll_to_result)

    def _scroll_to_result(self) -> None:
        if not self._alive():
            return
        with contextlib.suppress(tk.TclError):
            self.scroll.refresh()
            self.scroll.canvas.yview_moveto(1.0)

    def _apply(self) -> None:
        if self._busy or not self._alive():
            return
        text = get_text(self.result_text).strip()
        if not text:
            messagebox.showwarning(
                self._t("characters.outfitAi"),
                self._t("characters.outfitApplyEmpty"),
                parent=self.window,
            )
            return
        if len(text) > OUTFIT_TEXT_LIMIT:
            messagebox.showwarning(
                self._t("characters.outfitAi"),
                self._t("characters.outfitTooLong").format(count=len(text), max=OUTFIT_TEXT_LIMIT),
                parent=self.window,
            )
            return
        if not self.page.apply_outfit(text):
            return
        self._close()

    # -- web lookups window ------------------------------------------------------
    def _open_lookups(self) -> None:
        if not self._alive() or self._result is None:
            return
        lookups = list(self._result.get("lookups") or [])
        if not lookups:
            return
        dialog = tk.Toplevel(self.window)
        dialog.title(self._t("characters.outfitLookupsTitle"))
        dialog.configure(background=COLORS["surface"])
        dialog.transient(self.window)
        dialog.resizable(True, True)
        ttk.Label(
            dialog,
            text=self._t("characters.outfitLookupsSubtitle"),
            style="CardMuted.TLabel",
            wraplength=600,
            justify="left",
        ).pack(anchor="w", padx=16, pady=(14, 6))
        # Pack the bottom bar first so the expanding text area never clips it.
        buttons = tk.Frame(dialog, background=COLORS["surface"])
        buttons.pack(side="bottom", fill="x", padx=16, pady=12)
        ttk.Button(buttons, text=self._t("common.close"), command=dialog.destroy).pack(side="right")
        holder = tk.Frame(dialog, background=COLORS["surface"])
        scrollbar = ttk.Scrollbar(holder, orient="vertical")
        content = text_widget(holder, height=16)
        scrollbar.configure(command=content.yview)
        content.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        content.pack(side="left", fill="both", expand=True)
        holder.pack(fill="both", expand=True, padx=16, pady=(0, 6))
        chunks: list[str] = []
        for entry in lookups:
            query = str(entry.get("query") or "").strip()
            snippets = [
                str(snippet).strip()
                for snippet in (entry.get("snippets") or [])
                if str(snippet).strip()
            ]
            chunks.append(self._t("characters.outfitLookupsQuery").format(query=query))
            if snippets:
                chunks.extend(f"  • {snippet}" for snippet in snippets)
            else:
                chunks.append("  " + self._t("characters.outfitLookupsNoSnippets"))
            chunks.append("")
        set_text(content, "\n".join(chunks).strip() or self._t("characters.outfitLookupsEmpty"))
        content.configure(state="disabled")
        dialog.bind("<Escape>", lambda _event: dialog.destroy())

        def restore_grab(event: tk.Event | None = None) -> None:
            if event is not None and event.widget is not dialog:
                return
            if self._alive():
                with contextlib.suppress(tk.TclError):
                    self.window.grab_set()

        dialog.bind("<Destroy>", restore_grab, add="+")
        _center_over(dialog, self.window, 660, 540)
        dialog.minsize(460, 320)
        with contextlib.suppress(tk.TclError):
            dialog.update_idletasks()
        with contextlib.suppress(tk.TclError):
            dialog.grab_set()

    # -- resizing / closing ------------------------------------------------------
    def _on_resize(self, event: tk.Event | None = None) -> None:
        if event is not None and event.widget is not self.window:
            return
        if not self._alive():
            return
        with contextlib.suppress(tk.TclError):
            wrap = max(240, self.window.winfo_width() - 80)
            for label in self._wrap_labels:
                if label.winfo_exists():
                    label.configure(wraplength=wrap)

    def _on_escape(self, _event: tk.Event | None = None) -> str:
        self._close()
        return "break"

    def _close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._busy = False
        with contextlib.suppress(tk.TclError):
            self.window.grab_release()
        with contextlib.suppress(tk.TclError):
            self.window.destroy()


__all__ = ["MAX_IMAGES", "OutfitDialog", "open_outfit_dialog"]
