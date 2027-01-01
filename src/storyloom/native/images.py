"""Native local image library; no embedded HTML image viewer."""

from __future__ import annotations

import os
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Any

from PIL import Image, ImageTk

from .widgets import COLORS, FONT_FAMILY, Card, Page


class ImagesPage(Page):
    def _build(self) -> None:
        self.records: dict[str, dict[str, Any]] = {}
        self.preview_image: Any = None
        self.heading(self.t("nav.images"), self.t("images.subtitle"))
        toolbar = tk.Frame(self, background=COLORS["background"])
        toolbar.pack(fill="x", pady=(0, 12))
        ttk.Button(toolbar, text=self.t("common.refresh"), command=self.refresh).pack(side="left")
        ttk.Button(toolbar, text=self.t("images.retry"), command=self.retry).pack(
            side="left", padx=6
        )
        ttk.Button(toolbar, text=self.t("images.open"), command=self.open_image).pack(side="left")
        ttk.Button(toolbar, text=self.t("images.openFolder"), command=self.open_folder).pack(
            side="right"
        )
        body = ttk.Panedwindow(self, orient="horizontal")
        body.pack(fill="both", expand=True)
        left_card = Card(body, padding=14)
        right_card = Card(body, padding=16)
        body.add(left_card, weight=1)
        body.add(right_card, weight=1)
        left = left_card.body
        right = right_card.body
        tree_frame = tk.Frame(left, background=COLORS["surface"])
        tree_frame.pack(fill="both", expand=True)
        scrollbar = ttk.Scrollbar(tree_frame, orient="vertical")
        self.tree = ttk.Treeview(
            tree_frame,
            columns=("id", "status", "backend", "seed"),
            show="headings",
            selectmode="browse",
            yscrollcommand=scrollbar.set,
        )
        scrollbar.configure(command=self.tree.yview)
        scrollbar.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        for key, width in (("id", 56), ("status", 96), ("backend", 96), ("seed", 110)):
            self.tree.heading(key, text=self.t(f"images.{key}"))
            self.tree.column(key, width=width)
        self.tree.bind("<<TreeviewSelect>>", self.select)
        self.tree.bind("<Double-1>", lambda _event: self.open_image())
        preview_frame = tk.Frame(
            right,
            background=COLORS["surface_alt"],
            height=360,
            highlightthickness=1,
            highlightbackground=COLORS["line"],
        )
        preview_frame.pack(fill="both", expand=True)
        preview_frame.pack_propagate(False)
        self.preview = tk.Label(
            preview_frame,
            text=self.t("images.none"),
            background=COLORS["surface_alt"],
            foreground=COLORS["muted"],
            anchor="center",
            justify="center",
            wraplength=520,
        )
        self.preview.pack(fill="both", expand=True)
        self.details = tk.Label(
            right,
            text="",
            justify="left",
            anchor="w",
            background=COLORS["surface"],
            foreground=COLORS["muted"],
            wraplength=560,
            font=(FONT_FAMILY, 9),
        )
        self.details.pack(fill="x", pady=(12, 0))
        self.refresh()

    def refresh(self) -> None:
        selected = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        self.records = {}
        for record in self.runtime.images.list():
            node = str(record["id"])
            self.records[node] = record
            self.tree.insert(
                "",
                "end",
                node,
                values=(
                    record["id"],
                    record["status"],
                    record["backend"],
                    record["seed"] or "",
                ),
                text=str(record["id"]),
            )
        if selected and self.tree.exists(selected[0]):
            self.tree.selection_set(selected[0])
        elif self.tree.get_children():
            self.tree.selection_set(self.tree.get_children()[0])

    def selected(self) -> dict[str, Any] | None:
        selection = self.tree.selection()
        return self.records.get(selection[0]) if selection else None

    def select(self, _event: tk.Event | None = None) -> None:
        record = self.selected()
        if not record:
            return
        path = self.runtime.images.file_path(record["id"])
        self.preview_image = None
        if path and path.suffix.lower() in {".png", ".gif", ".jpg", ".jpeg", ".webp"}:
            try:
                with Image.open(path) as source:
                    source.thumbnail((480, 340))
                    self.preview_image = ImageTk.PhotoImage(source.copy(), master=self.preview)
                self.preview.configure(image=self.preview_image, text="")
            except (OSError, tk.TclError):
                self.preview.configure(image="", text=path.name)
        else:
            self.preview.configure(image="", text=path.name if path else record["status"])
        duration = f"{record['duration_ms']} ms" if record["duration_ms"] is not None else "—"
        self.details.configure(
            text=(
                f"ID: {record['id']}\n{self.t('images.status')}: {record['status']}\n"
                f"{self.t('images.backend')}: {record['backend']}\n"
                f"{self.t('images.seed')}: {record['seed'] or '—'}\n"
                f"{record['width']} × {record['height']}  ·  {duration}\n"
                f"{record['error'] or ''}"
            )
        )

    def retry(self) -> None:
        record = self.selected()
        if not record:
            return
        payload = self.runtime.images.retry_payload(record["id"])
        if not payload:
            self.app.show_error("This image has no reproducible prompt record.")
            return
        self.run_background(
            lambda: self.runtime.generate_image(payload), lambda _result: self.refresh()
        )

    def open_image(self) -> None:
        record = self.selected()
        path = self.runtime.images.file_path(record["id"]) if record else None
        if path:
            self._open_path(path)

    def open_folder(self) -> None:
        self._open_path(self.runtime.data_dir)

    def _open_path(self, path: Path) -> None:
        try:
            if sys.platform == "win32":
                os.startfile(path)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except OSError as exc:
            self.app.show_error(str(exc))
