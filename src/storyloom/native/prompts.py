"""Native prompt workshop with editable scene fields and local exports."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Any

from .widgets import (
    COLORS,
    Card,
    Page,
    get_text,
    labeled_text,
    section_title,
    set_text,
    text_widget,
)

SIZES = {"1024 × 1024": (1024, 1024), "832 × 1216": (832, 1216), "1216 × 832": (1216, 832)}


class PromptsPage(Page):
    def _build(self) -> None:
        self.article: dict[str, Any] | None = None
        self.run: dict[str, Any] | None = None
        self.item: dict[str, Any] | None = None
        self.styles: dict[str, dict[str, Any]] = {}
        self.heading(self.t("nav.prompts"), self.t("prompts.subtitle"))

        source_card = Card(self, padding=14)
        source_card.pack(fill="x")
        ttk.Label(source_card.body, text=self.t("prompts.source"), style="CardLabel.TLabel").pack(
            anchor="w", pady=(0, 6)
        )
        self.source = text_widget(source_card.body, height=3)
        self.source.pack(fill="x")

        controls_card = Card(self, padding=12)
        controls_card.pack(fill="x", pady=10)
        controls = controls_card.body
        options = tk.Frame(controls, background=COLORS["surface"])
        options.pack(fill="x")
        ttk.Label(options, text=self.t("prompts.style"), style="Card.TLabel").pack(side="left")
        self.style = ttk.Combobox(options, state="readonly", width=20)
        self.style.pack(side="left", padx=(6, 12))
        ttk.Label(options, text=self.t("prompts.count"), style="Card.TLabel").pack(side="left")
        self.count = ttk.Spinbox(options, from_=1, to=12, width=4)
        self.count.set(3)
        self.count.pack(side="left", padx=(6, 12))
        ttk.Label(options, text=self.t("prompts.size"), style="Card.TLabel").pack(side="left")
        self.size = ttk.Combobox(options, state="readonly", values=list(SIZES), width=12)
        self.size.set(next(iter(SIZES)))
        self.size.pack(side="left", padx=6)
        self.generate_button = ttk.Button(
            controls,
            text=self.t("prompts.generate"),
            style="Accent.TButton",
            command=self.generate,
        )
        self.generate_button.pack(anchor="e", pady=(8, 0))

        body = ttk.Panedwindow(self, orient="horizontal")
        body.pack(fill="both", expand=True)
        history_card = Card(body, padding=14, width=220)
        history_card.pack_propagate(False)
        editor_card = Card(body, padding=16)
        body.add(history_card, weight=0)
        body.add(editor_card, weight=1)
        history = history_card.body
        editor = editor_card.body
        top_history = tk.Frame(history, background=COLORS["surface"])
        top_history.pack(fill="x")
        section_title(top_history, self.t("prompts.history")).pack(side="left")
        ttk.Button(
            top_history,
            text="↻",
            width=2,
            style="Compact.TButton",
            command=self.refresh_history,
        ).pack(side="right")
        history_frame = tk.Frame(history, background=COLORS["surface"])
        history_frame.pack(fill="both", expand=True, pady=(8, 0))
        history_scroll = ttk.Scrollbar(history_frame, orient="vertical")
        self.history = ttk.Treeview(
            history_frame,
            show="tree",
            selectmode="browse",
            height=18,
            yscrollcommand=history_scroll.set,
        )
        history_scroll.configure(command=self.history.yview)
        history_scroll.pack(side="right", fill="y")
        self.history.pack(side="left", fill="both", expand=True)
        self.history.bind("<<TreeviewSelect>>", self.select_history)

        scene_bar = tk.Frame(editor, background=COLORS["surface"])
        scene_bar.pack(fill="x", pady=(0, 8))
        ttk.Label(scene_bar, text=self.t("prompts.scene"), style="Card.TLabel").pack(side="left")
        self.scene = ttk.Combobox(scene_bar, state="readonly", width=14)
        self.scene.pack(side="left", padx=8)
        self.scene.bind("<<ComboboxSelected>>", self.select_scene)
        ttk.Button(scene_bar, text=self.t("prompts.saveItem"), command=self.save_item).pack(
            side="right"
        )
        tabs = ttk.Notebook(editor)
        positive_frame, self.positive = labeled_text(tabs, self.t("prompts.positive"), height=8)
        negative_frame, self.negative = labeled_text(tabs, self.t("prompts.negative"), height=8)
        style_frame, self.style_en = labeled_text(tabs, self.t("prompts.styleEn"), height=8)
        reference_frame, self.reference = labeled_text(
            tabs, self.t("prompts.translation"), height=8
        )
        tabs.add(positive_frame, text=self.t("prompts.tabPositive"))
        tabs.add(negative_frame, text=self.t("prompts.tabNegative"))
        tabs.add(style_frame, text=self.t("prompts.tabStyle"))
        tabs.add(reference_frame, text=self.t("prompts.tabReference"))
        final_frame, self.final = labeled_text(tabs, self.t("prompts.final"), height=8)
        tabs.add(final_frame, text=self.t("prompts.tabFinal"))
        bottom = tk.Frame(editor, background=COLORS["surface"])
        ttk.Button(bottom, text=self.t("common.copy"), command=self.copy_final).pack(side="left")
        self.english_only = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            bottom,
            text=self.t("prompts.englishOnly"),
            variable=self.english_only,
            style="Card.TCheckbutton",
        ).pack(side="left", padx=8)
        ttk.Button(bottom, text=self.t("prompts.exportRun"), command=self.export_run).pack(
            side="left"
        )
        ttk.Button(
            bottom,
            text=self.t("prompts.generateImage"),
            style="Accent.TButton",
            command=self.generate_image,
        ).pack(side="right")
        bottom.pack(side="bottom", fill="x")
        tabs.pack(fill="both", expand=True)
        self.refresh_styles()
        self.refresh_history()

    def refresh_styles(self) -> None:
        self.styles = {
            f"{style['name']} / {style['name_en']}": style for style in self.runtime.styles()
        }
        self.style["values"] = list(self.styles)
        if self.styles and not self.style.get():
            self.style.set(next(iter(self.styles)))

    def set_source(self, content: str, article: dict[str, Any] | None = None) -> None:
        set_text(self.source, content)
        self.article = article

    def generate(self) -> None:
        source = get_text(self.source).strip()
        style = self.styles.get(self.style.get())
        if not source or not style:
            self.app.show_error(self.t("writing.empty"))
            return
        width, height = SIZES[self.size.get()]
        try:
            count = int(self.count.get().strip())
        except (TypeError, ValueError):
            self.app.show_error(self.t("prompts.countInvalid"))
            return
        if count < 1 or count > 12:
            self.app.show_error(self.t("prompts.countInvalid"))
            return
        article_id = self.article["id"] if self.article else None
        self.generate_button.state(["disabled"])

        def work() -> dict[str, Any]:
            return self.runtime.generate_prompts(
                source,
                style["id"],
                count,
                width,
                height,
                False,
                article_id,
            )

        def done(result: dict[str, Any] | None) -> None:
            self.generate_button.state(["!disabled"])
            if result is None:
                return
            self.show_run(result)
            self.refresh_history(result["id"])
            self.app.set_status(self.t("prompts.generated"))

        self.run_background(work, done, failed=lambda _exc: done(None))

    def refresh_history(self, select_id: int | None = None) -> None:
        self.history.delete(*self.history.get_children())
        for run in self.runtime.prompts.history():
            node = str(run["id"])
            label = f"#{run['id']}  {run['style_name']}  ({run['scene_count']})"
            self.history.insert("", "end", node, text=label)
        if select_id and self.history.exists(str(select_id)):
            self.history.selection_set(str(select_id))

    def select_history(self, _event: tk.Event | None = None) -> None:
        selection = self.history.selection()
        if selection:
            result = self.runtime.prompts.get_run(int(selection[0]))
            if result:
                self.show_run(result)

    def show_run(self, result: dict[str, Any]) -> None:
        self.run = result
        set_text(self.source, result["source_text"])
        self.scene["values"] = [
            f"{self.t('prompts.scene')} {item['scene_index']}" for item in result["items"]
        ]
        if result["items"]:
            self.scene.current(0)
            self.show_item(result["items"][0])
        else:
            self.item = None
            self.scene.set("")
            for widget in (self.positive, self.negative, self.style_en, self.reference, self.final):
                set_text(widget, "")

    def select_scene(self, _event: tk.Event | None = None) -> None:
        if self.run and self.scene.current() >= 0:
            self.show_item(self.run["items"][self.scene.current()])

    def show_item(self, item: dict[str, Any]) -> None:
        self.item = item
        set_text(self.positive, item["positive_en"])
        set_text(self.negative, item["negative_en"])
        set_text(self.style_en, item["style_en"])
        reference = (
            f"{item['positive_zh']}\n\n{item['negative_zh']}\n\n"
            f"{item['style_zh']}\n\n{item['notes']}"
        )
        set_text(self.reference, reference.strip())
        set_text(self.final, item["final_positive"])

    def save_item(self) -> bool:
        if not self.item:
            return False
        values = {
            "positive_en": get_text(self.positive),
            "negative_en": get_text(self.negative),
            "style_en": get_text(self.style_en),
        }
        result = self.runtime.update_prompt(self.item["id"], values)
        index = self.scene.current()
        if self.run and 0 <= index < len(self.run["items"]):
            self.run["items"][index] = result
        self.item = result
        set_text(self.final, result["final_positive"])
        self.app.set_status(self.t("prompts.saved"))
        return True

    def copy_final(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(get_text(self.final))

    def export_run(self) -> None:
        if not self.run:
            self.app.show_error(self.t("prompts.selectRun"))
            return
        filename = filedialog.asksaveasfilename(
            parent=self,
            defaultextension=".json",
            initialfile=f"prompt-run-{self.run['id']}.json",
            filetypes=[("JSON", "*.json"), ("CSV", "*.csv"), ("Text", "*.txt")],
        )
        if not filename:
            return
        fmt = Path(filename).suffix.lower().lstrip(".")
        if fmt not in {"json", "csv", "txt"}:
            self.app.show_error("Choose JSON, CSV, or TXT.")
            return
        try:
            content = self.runtime.export_prompts(self.run["id"], fmt, self.english_only.get())
            Path(filename).write_text(content, encoding="utf-8")
        except (OSError, ValueError) as exc:
            self.app.show_error(str(exc))

    def generate_image(self) -> None:
        if not self.run or not self.item:
            self.app.show_error(self.t("prompts.selectRun"))
            return
        self.save_item()
        payload = {
            "prompt_item_id": self.item["id"],
            "run_id": self.run["id"],
            "positive": self.item["final_positive"],
            "negative": self.item["negative_en"],
            "width": self.run["width"],
            "height": self.run["height"],
            "seed": -1,
        }

        def work() -> dict[str, Any]:
            return self.runtime.generate_image(payload)

        def done(_result: dict[str, Any]) -> None:
            self.app.pages["images"].refresh()
            self.app.show_page("images")

        self.run_background(work, done)
