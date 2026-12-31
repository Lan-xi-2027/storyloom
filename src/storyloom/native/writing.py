"""Native streaming writing workspace with cooperative cancellation."""

from __future__ import annotations

import asyncio
import threading
import tkinter as tk
from tkinter import simpledialog, ttk
from typing import Any

from storyloom.services.characters import resolve_mentions

from .widgets import (
    COLORS,
    FONT_FAMILY,
    Card,
    Page,
    get_text,
    set_text,
    text_widget,
)


class WritingPage(Page):
    def _build(self) -> None:
        self.article: dict[str, Any] | None = None
        self.cancel_event = threading.Event()
        self.generating = False
        self.characters: list[dict[str, Any]] = []
        self.heading(self.t("nav.writing"), self.t("writing.subtitle"))

        controls = Card(self, padding=14)
        controls.pack(fill="x", pady=(0, 12))
        bar = controls.body
        self.mode = tk.StringVar(value="continue")
        ttk.Radiobutton(
            bar,
            text=self.t("writing.continue"),
            value="continue",
            variable=self.mode,
            style="Card.TRadiobutton",
        ).pack(side="left")
        ttk.Radiobutton(
            bar,
            text=self.t("writing.rewrite"),
            value="rewrite",
            variable=self.mode,
            style="Card.TRadiobutton",
        ).pack(side="left", padx=14)
        self.generate_button = ttk.Button(
            bar, text=self.t("writing.generate"), style="Accent.TButton", command=self.generate
        )
        self.generate_button.pack(side="right")
        self.stop_button = ttk.Button(bar, text=self.t("writing.stop"), command=self.stop)
        self.stop_button.pack(side="right", padx=(0, 8))
        self.stop_button.state(["disabled"])

        body = tk.Frame(self, background=COLORS["background"])
        body.pack(fill="both", expand=True)

        sidebar = tk.Frame(body, background=COLORS["background"], width=360)
        sidebar.pack(side="right", fill="y", padx=(14, 0))
        sidebar.pack_propagate(False)

        panes = ttk.Panedwindow(body, orient="vertical")
        panes.pack(side="left", fill="both", expand=True)
        source_card = Card(panes, padding=14)
        output_card = Card(panes, padding=14)
        panes.add(source_card, weight=1)
        panes.add(output_card, weight=1)
        ttk.Label(source_card.body, text=self.t("writing.source"), style="CardLabel.TLabel").pack(
            anchor="w", pady=(0, 6)
        )
        self.source = text_widget(source_card.body, height=10)
        self.source.pack(fill="both", expand=True)
        ttk.Label(output_card.body, text=self.t("writing.output"), style="CardLabel.TLabel").pack(
            anchor="w", pady=(0, 6)
        )
        self.output = text_widget(output_card.body, height=10)
        self.output.pack(fill="both", expand=True)

        instruction_card = Card(sidebar, padding=12)
        instruction_card.pack(fill="x", pady=(0, 10))
        ttk.Label(
            instruction_card.body,
            text=self.t("writing.instruction"),
            style="CardLabel.TLabel",
        ).pack(anchor="w", pady=(0, 6))
        self.instruction = text_widget(instruction_card.body, height=3)
        self.instruction.pack(fill="both", expand=True)

        character_card = Card(sidebar, padding=14)
        char_header = tk.Frame(character_card.body, background=COLORS["surface"])
        char_header.pack(fill="x", pady=(0, 6))
        ttk.Label(char_header, text=self.t("writing.characters"), style="CardLabel.TLabel").pack(
            side="left"
        )
        ttk.Button(
            char_header,
            text=self.t("common.refresh"),
            style="Ghost.TButton",
            command=self.refresh_characters,
        ).pack(side="right")
        char_frame = tk.Frame(character_card.body, background=COLORS["surface"])
        char_frame.pack(fill="both", expand=True)
        char_scroll = ttk.Scrollbar(char_frame, orient="vertical")
        self.character_list = tk.Listbox(
            char_frame,
            selectmode="extended",
            exportselection=False,
            activestyle="none",
            height=6,
            relief="flat",
            borderwidth=0,
            highlightthickness=1,
            highlightbackground=COLORS["line"],
            highlightcolor=COLORS["accent"],
            background=COLORS["surface"],
            foreground=COLORS["ink"],
            selectbackground=COLORS["selection"],
            selectforeground=COLORS["ink"],
            font=(FONT_FAMILY, 10),
            yscrollcommand=char_scroll.set,
        )
        char_scroll.configure(command=self.character_list.yview)
        char_scroll.pack(side="right", fill="y")
        self.character_list.pack(side="left", fill="both", expand=True)
        self.character_list.bind("<Double-1>", lambda _event: self.insert_mention())
        mention_row = tk.Frame(character_card.body, background=COLORS["surface"])
        mention_row.pack(fill="x", pady=(8, 0))
        ttk.Label(mention_row, text=self.t("writing.characterHint"), style="CardMuted.TLabel").pack(
            side="left"
        )
        ttk.Button(
            mention_row, text=self.t("writing.insertMention"), command=self.insert_mention
        ).pack(side="right")

        actions_card = Card(sidebar, padding=14)
        actions_card.pack(side="bottom", fill="x")
        action_row = tk.Frame(actions_card.body, background=COLORS["surface"])
        action_row.pack(fill="x", pady=(0, 8))
        action_row.columnconfigure(0, weight=1, uniform="writing-actions")
        action_row.columnconfigure(1, weight=1, uniform="writing-actions")
        ttk.Button(action_row, text=self.t("writing.replace"), command=self.replace).grid(
            row=0, column=0, sticky="ew", padx=(0, 4)
        )
        ttk.Button(action_row, text=self.t("writing.append"), command=self.append).grid(
            row=0, column=1, sticky="ew", padx=(4, 0)
        )
        ttk.Button(
            actions_card.body,
            text=self.t("writing.saveArticle"),
            style="Accent.TButton",
            command=self.save_article,
        ).pack(fill="x")
        character_card.pack(fill="both", expand=True, pady=(0, 10))

    def on_show(self) -> None:
        self.refresh_characters()

    def set_source(self, content: str, article: dict[str, Any] | None = None) -> None:
        set_text(self.source, content)
        self.article = article

    def refresh_characters(self) -> None:
        selected_ids = {
            self.characters[index]["id"]
            for index in self.character_list.curselection()
            if index < len(self.characters)
        }
        self.characters = self.runtime.characters.list()
        self.character_list.delete(0, "end")
        for character in self.characters:
            role = character.get("role") or ""
            if len(role) > 18:
                role = role[:18] + "…"
            label = f"{character['name']}  ·  {role}" if role else character["name"]
            self.character_list.insert("end", label)
        for index, character in enumerate(self.characters):
            if character["id"] in selected_ids:
                self.character_list.selection_set(index)

    def insert_mention(self) -> None:
        selection = self.character_list.curselection()
        if not selection:
            self.app.set_status(self.t("writing.selectCharacter"))
            return
        character = self.characters[selection[0]]
        self.instruction.insert("insert", f"@{character['name']} ")
        self.instruction.focus_set()

    def selected_characters(self, instruction: str) -> list[dict[str, Any]]:
        chosen: dict[int, dict[str, Any]] = {}
        for index in self.character_list.curselection():
            if index < len(self.characters):
                character = self.characters[index]
                chosen[character["id"]] = character
        for character in resolve_mentions(instruction, self.characters):
            chosen[character["id"]] = character
        return list(chosen.values())

    def generate(self) -> None:
        if self.generating:
            return
        source = get_text(self.source).strip()
        if not source:
            self.app.show_error(self.t("writing.empty"))
            return
        instruction = get_text(self.instruction)
        profiles = self.selected_characters(instruction)
        self.cancel_event.clear()
        self.generating = True
        set_text(self.output, "")
        self.generate_button.state(["disabled"])
        self.stop_button.state(["!disabled"])
        self.app.set_status(self.t("common.working"))

        async def collect() -> None:
            async for token in self.runtime.write(
                self.mode.get(), source, instruction, characters=profiles
            ):
                if self.cancel_event.is_set():
                    break
                self._events.put((self._append_token, (token,)))
                await asyncio.sleep(0)

        def work() -> None:
            asyncio.run(collect())

        def done(_result: Any) -> None:
            self.generating = False
            self.generate_button.state(["!disabled"])
            self.stop_button.state(["disabled"])
            self.app.set_status(
                self.t("writing.cancelled")
                if self.cancel_event.is_set()
                else self.t("writing.done")
            )

        self.run_background(work, done, busy=False)

    def _append_token(self, token: str) -> None:
        self.output.insert("end", token)
        self.output.see("end")

    def stop(self) -> None:
        self.cancel_event.set()
        self.stop_button.state(["disabled"])

    def replace(self) -> None:
        set_text(self.source, get_text(self.output))

    def append(self) -> None:
        source = get_text(self.source).rstrip()
        output = get_text(self.output).strip()
        set_text(self.source, f"{source}\n\n{output}".strip())

    def save_article(self) -> None:
        title = simpledialog.askstring(
            self.t("writing.saveArticle"), self.t("common.title"), parent=self
        )
        if not title or not title.strip():
            return
        article = self.runtime.articles.create(title.strip(), get_text(self.source))
        self.article = article
        self.app.pages["articles"].refresh_list(article["id"])
        self.app.set_status(self.t("library.saved"))

    def close(self) -> None:
        self.cancel_event.set()
        super().close()
