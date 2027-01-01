"""Native style-template editor and safe YAML/JSON import/export."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from storyloom.promptlab.styles import (
    StyleTemplate,
    delete_style,
    export_style,
    parse_style,
    save_style,
)

from .widgets import COLORS, Card, Page, get_text, labeled_text


class StyleDialog(tk.Toplevel):
    def __init__(self, parent: tk.Misc, style: dict[str, Any] | None = None):
        super().__init__(parent)
        self.title("Style template / 风格模板")
        self.geometry("740x780")
        self.minsize(620, 650)
        self.configure(background=COLORS["background"])
        self.result: StyleTemplate | None = None
        self.transient(parent)
        self.grab_set()
        card = Card(self, padding=20)
        card.pack(fill="both", expand=True, padx=16, pady=16)
        frame = card.body
        self.values: dict[str, tk.Variable] = {}
        fields = [
            ("id", "ID (lowercase, numbers, hyphens)"),
            ("name", "Name / 中文名称"),
            ("name_en", "English name"),
            ("description", "Description"),
        ]
        for row, (key, label) in enumerate(fields):
            ttk.Label(frame, text=label, style="CardLabel.TLabel").grid(
                row=row, column=0, sticky="w", pady=5
            )
            variable = tk.StringVar(value=(style or {}).get(key, ""))
            self.values[key] = variable
            ttk.Entry(frame, textvariable=variable, width=64).grid(
                row=row, column=1, sticky="ew", pady=5, padx=(12, 0)
            )
        self.editors: dict[str, tk.Text] = {}
        editor_frame = tk.Frame(frame, background=COLORS["surface"])
        editor_frame.grid(row=4, column=0, columnspan=2, sticky="nsew", pady=8)
        for key in ("style", "positive", "negative", "notes"):
            holder, editor = labeled_text(editor_frame, key, height=4)
            holder.pack(fill="both", expand=True, pady=3)
            editor.insert("1.0", (style or {}).get(key, ""))
            self.editors[key] = editor
        frame.rowconfigure(4, weight=1)
        frame.columnconfigure(1, weight=1)
        actions = tk.Frame(frame, background=COLORS["surface"])
        actions.grid(row=5, column=0, columnspan=2, sticky="e")
        ttk.Button(actions, text="Save / 保存", style="Accent.TButton", command=self.save).pack(
            side="right"
        )
        ttk.Button(actions, text="Cancel / 取消", command=self.destroy).pack(side="right", padx=8)

    def save(self) -> None:
        try:
            self.result = StyleTemplate.model_validate(
                {
                    **{key: value.get() for key, value in self.values.items()},
                    **{key: get_text(editor) for key, editor in self.editors.items()},
                }
            )
        except ValueError as exc:
            messagebox.showerror("Style template", str(exc), parent=self)
            return
        self.destroy()


class StylesPage(Page):
    def _build(self) -> None:
        self.heading(
            "Style templates / 风格模板", "Reusable generic style presets / 可复用风格预设"
        )
        actions = tk.Frame(self, background=COLORS["background"])
        actions.pack(fill="x", pady=(0, 12))
        for index, (label, command) in enumerate(
            (
                ("New / 新建", self.new),
                ("Edit / 编辑", self.edit),
                ("Import / 导入", self.import_style),
                ("Export / 导出", self.export),
                ("Delete / 删除", self.delete),
            )
        ):
            style = "Accent.TButton" if index == 0 else "TButton"
            ttk.Button(actions, text=label, style=style, command=command).pack(
                side="left", padx=(0, 6)
            )
        card = Card(self, padding=14)
        card.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(card.body, columns=("name", "description"), show="headings")
        self.tree.heading("name", text="Name / 名称")
        self.tree.heading("description", text="Description / 描述")
        self.tree.column("name", width=240, stretch=False)
        self.tree.column("description", width=480, stretch=True)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda _event: self.edit())
        self.styles: dict[str, dict[str, Any]] = {}
        self.refresh()

    def refresh(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self.styles = {}
        for style in self.runtime.styles():
            self.styles[style["id"]] = style
            self.tree.insert("", "end", style["id"], values=(style["name"], style["description"]))

    def selected(self) -> dict[str, Any] | None:
        selection = self.tree.selection()
        return self.styles.get(selection[0]) if selection else None

    def new(self) -> None:
        self.open_editor(None)

    def edit(self) -> None:
        selected = self.selected()
        if selected:
            self.open_editor(selected)

    def open_editor(self, style: dict[str, Any] | None) -> None:
        dialog = StyleDialog(self, style)
        self.wait_window(dialog)
        if dialog.result:
            try:
                save_style(self.runtime.data_dir, dialog.result)
            except (OSError, ValueError) as exc:
                self.app.show_error(str(exc))
                return
            self.refresh()
            self.app.pages["prompts"].refresh_styles()

    def import_style(self) -> None:
        filename = filedialog.askopenfilename(
            parent=self, filetypes=[("Style templates", "*.yaml *.yml *.json")]
        )
        if not filename:
            return
        try:
            path = Path(filename)
            style = parse_style(path.read_bytes(), path.name)
            save_style(self.runtime.data_dir, style)
        except (OSError, ValueError) as exc:
            self.app.show_error(str(exc))
            return
        self.refresh()
        self.app.pages["prompts"].refresh_styles()

    def export(self) -> None:
        style = self.selected()
        if not style:
            return
        filename = filedialog.asksaveasfilename(
            parent=self,
            initialfile=f"{style['id']}.yaml",
            defaultextension=".yaml",
            filetypes=[("YAML", "*.yaml"), ("JSON", "*.json")],
        )
        if filename:
            fmt = "json" if filename.lower().endswith(".json") else "yaml"
            try:
                content = export_style(StyleTemplate.model_validate(style), fmt)[0]
                Path(filename).write_text(content, encoding="utf-8")
            except (OSError, ValueError) as exc:
                self.app.show_error(str(exc))

    def delete(self) -> None:
        style = self.selected()
        if not style or not messagebox.askyesno(
            "Delete / 删除", self.t("common.confirmDelete"), parent=self
        ):
            return
        if not delete_style(self.runtime.data_dir, style["id"]):
            self.app.show_error("Built-in styles cannot be deleted. / 内置风格不能删除。")
            return
        self.refresh()
        self.app.pages["prompts"].refresh_styles()
