"""Native character-profile workspace with LLM extraction from articles."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any

from .widgets import COLORS, Card, Page, get_text, set_text, text_widget

TEXT_FIELDS = (
    "summary",
    "appearance",
    "personality",
    "background",
    "relationships",
    "voice",
    "notes",
)
LINE_FIELDS = ("name", "aliases", "role")


class CharactersPage(Page):
    def _build(self) -> None:
        self.current: dict[str, Any] | None = None
        self.characters: dict[str, dict[str, Any]] = {}
        self.heading(self.t("nav.characters"), self.t("characters.subtitle"))

        toolbar = tk.Frame(self, background=COLORS["background"])
        toolbar.pack(fill="x", pady=(0, 14))
        ttk.Button(
            toolbar, text=self.t("characters.new"), style="Accent.TButton", command=self.clear_form
        ).pack(side="left")
        ttk.Button(toolbar, text=self.t("common.save"), command=self.save).pack(side="left", padx=6)
        ttk.Button(
            toolbar, text=self.t("common.delete"), style="Danger.TButton", command=self.delete
        ).pack(side="left")
        self.extract_button = ttk.Button(
            toolbar,
            text=self.t("characters.extract"),
            style="Accent.TButton",
            command=self.choose_articles,
        )
        self.extract_button.pack(side="right")

        panes = ttk.Panedwindow(self, orient="horizontal")
        panes.pack(fill="both", expand=True)
        left_card = Card(panes, padding=14, width=300)
        left_card.pack_propagate(False)
        right_card = Card(panes, padding=18)
        panes.add(left_card, weight=0)
        panes.add(right_card, weight=1)
        left = left_card.body
        right = right_card.body

        ttk.Label(left, text=self.t("characters.list"), style="CardTitle.TLabel").pack(anchor="w")
        self.search = ttk.Entry(left, width=18)
        self.search.pack(fill="x", pady=(10, 10))
        self.search.bind("<Return>", lambda _event: self.refresh_list())
        tree_frame = tk.Frame(left, background=COLORS["surface"])
        tree_frame.pack(fill="both", expand=True)
        scrollbar = ttk.Scrollbar(tree_frame, orient="vertical")
        self.tree = ttk.Treeview(
            tree_frame, show="tree", selectmode="browse", yscrollcommand=scrollbar.set
        )
        scrollbar.configure(command=self.tree.yview)
        scrollbar.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.select_character)
        ttk.Label(
            left, text=self.t("characters.hint"), style="CardMuted.TLabel", wraplength=240
        ).pack(anchor="w", pady=(10, 0))

        tabs = ttk.Notebook(right)
        tabs.pack(fill="both", expand=True)
        basics = tk.Frame(tabs, background=COLORS["surface"])
        look = tk.Frame(tabs, background=COLORS["surface"])
        story = tk.Frame(tabs, background=COLORS["surface"])
        tabs.add(basics, text=self.t("characters.tabBasics"))
        tabs.add(look, text=self.t("characters.tabLook"))
        tabs.add(story, text=self.t("characters.tabStory"))

        self.fields: dict[str, tk.Text] = {}
        lines = tk.Frame(basics, background=COLORS["surface"])
        lines.pack(fill="x")
        self.name = self._line(lines, "characters.name")
        self.aliases = self._line(lines, "characters.aliases")
        self.role = self._line(lines, "characters.role")
        self._text_into(basics, "characters.summary", "summary", height=4)
        self._text_into(basics, "characters.voice", "voice", height=2)
        self._text_into(look, "characters.appearance", "appearance", height=7)
        self._text_into(look, "characters.personality", "personality", height=7)
        self._text_into(story, "characters.background", "background", height=5)
        self._text_into(story, "characters.relationships", "relationships", height=4)
        self._text_into(story, "characters.notes", "notes", height=3)
        self.refresh_list()

    def _line(self, parent: tk.Frame, key: str) -> ttk.Entry:
        row = tk.Frame(parent, background=COLORS["surface"])
        row.pack(fill="x", pady=5)
        ttk.Label(row, text=self.t(key), style="CardLabel.TLabel", width=12).pack(side="left")
        widget = ttk.Entry(row)
        widget.pack(side="left", fill="x", expand=True)
        return widget

    def _text_into(self, parent: tk.Frame, label_key: str, field: str, *, height: int) -> None:
        holder = tk.Frame(parent, background=COLORS["surface"])
        holder.pack(fill="both", expand=True, pady=5)
        ttk.Label(holder, text=self.t(label_key), style="CardLabel.TLabel").pack(
            anchor="w", pady=(0, 4)
        )
        widget = text_widget(holder, height=height)
        widget.pack(fill="both", expand=True)
        self.fields[field] = widget

    def on_show(self) -> None:
        self.refresh_list()

    def refresh_list(self, select_id: int | None = None) -> None:
        self.tree.delete(*self.tree.get_children())
        self.characters = {}
        for character in self.runtime.characters.list(self.search.get().strip()):
            node = str(character["id"])
            self.characters[node] = character
            role = character.get("role") or ""
            label = f"{character['name']}  ·  {role}" if role else character["name"]
            self.tree.insert("", "end", node, text=label)
        if select_id is not None and self.tree.exists(str(select_id)):
            self.tree.selection_set(str(select_id))
            self.tree.see(str(select_id))

    def select_character(self, _event: tk.Event | None = None) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        character = self.runtime.characters.get(int(selection[0]))
        if character:
            self.load(character)

    def load(self, character: dict[str, Any]) -> None:
        self.current = character
        self.name.delete(0, "end")
        self.name.insert(0, character.get("name", ""))
        self.aliases.delete(0, "end")
        self.aliases.insert(0, character.get("aliases", ""))
        self.role.delete(0, "end")
        self.role.insert(0, character.get("role", ""))
        for field in TEXT_FIELDS:
            set_text(self.fields[field], character.get(field, "") or "")

    def clear_form(self) -> None:
        self.current = None
        self.tree.selection_remove(self.tree.selection())
        for entry in (self.name, self.aliases, self.role):
            entry.delete(0, "end")
        for field in TEXT_FIELDS:
            set_text(self.fields[field], "")
        self.name.focus_set()

    def candidate(self) -> dict[str, Any]:
        data = {
            "name": self.name.get().strip(),
            "aliases": self.aliases.get().strip(),
            "role": self.role.get().strip(),
        }
        for field in TEXT_FIELDS:
            data[field] = get_text(self.fields[field]).strip()
        return data

    def save(self) -> None:
        data = self.candidate()
        if not data["name"]:
            self.app.show_error(self.t("characters.name"))
            return
        try:
            if self.current:
                result = self.runtime.characters.update(self.current["id"], data)
            else:
                result = self.runtime.characters.create(data)
        except ValueError as exc:
            self.app.show_error(str(exc))
            return
        if result:
            self.load(result)
            self.refresh_list(result["id"])
            self._notify_writing()
            self.app.set_status(self.t("characters.saved"))

    def delete(self) -> None:
        if not self.current:
            self.app.set_status(self.t("characters.select"))
            return
        if not messagebox.askyesno(
            self.t("common.delete"), self.t("common.confirmDelete"), parent=self
        ):
            return
        self.runtime.characters.delete(self.current["id"])
        self.clear_form()
        self.refresh_list()
        self._notify_writing()
        self.app.set_status(self.t("characters.deleted"))

    def _notify_writing(self) -> None:
        writing = self.app.pages.get("writing")
        if writing is not None:
            writing.refresh_characters()

    def choose_articles(self) -> None:
        articles = self.runtime.articles.list()
        if not articles:
            self.app.show_error(self.t("characters.noArticle"))
            return
        dialog = tk.Toplevel(self)
        dialog.title(self.t("characters.extract"))
        dialog.configure(background=COLORS["surface"])
        dialog.transient(self.winfo_toplevel())
        dialog.geometry("460x420")
        ttk.Label(
            dialog,
            text=self.t("characters.chooseArticles"),
            style="CardLabel.TLabel",
            wraplength=420,
        ).pack(anchor="w", padx=16, pady=(16, 8))
        list_frame = tk.Frame(dialog, background=COLORS["surface"])
        list_frame.pack(fill="both", expand=True, padx=16)
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical")
        tree = ttk.Treeview(
            list_frame,
            show="tree",
            selectmode="extended",
            yscrollcommand=scrollbar.set,
            height=12,
        )
        scrollbar.configure(command=tree.yview)
        scrollbar.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        for article in articles:
            tree.insert("", "end", str(article["id"]), text=article["title"])
        buttons = tk.Frame(dialog, background=COLORS["surface"])
        buttons.pack(fill="x", padx=16, pady=12)
        ttk.Button(
            buttons,
            text=self.t("characters.selectAll"),
            command=lambda: tree.selection_set(tree.get_children()),
        ).pack(side="left")
        ttk.Button(
            buttons,
            text=self.t("characters.clearSelection"),
            command=lambda: tree.selection_remove(tree.selection()),
        ).pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text=self.t("common.cancel"), command=dialog.destroy).pack(side="right")

        def start() -> None:
            article_ids = [int(node) for node in tree.selection()]
            if not article_ids:
                messagebox.showwarning(
                    self.t("characters.extract"),
                    self.t("characters.pickArticles"),
                    parent=dialog,
                )
                return
            dialog.destroy()
            self.extract_batch(article_ids)

        ttk.Button(
            buttons, text=self.t("characters.extract"), style="Accent.TButton", command=start
        ).pack(side="right", padx=(0, 8))
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.grab_set()
        dialog.wait_window()

    def extract_batch(self, article_ids: list[int]) -> None:
        self.extract_button.state(["disabled"])

        def progress(done: int, total: int, outcome: dict[str, Any]) -> None:
            self._events.put(
                (
                    self.app.set_status,
                    (
                        self.t("characters.batchProgress").format(
                            done=done, total=total, title=outcome["title"]
                        ),
                    ),
                )
            )

        def work() -> dict[str, Any]:
            return self.runtime.extract_characters_batch(article_ids, progress=progress)

        def done(result: dict[str, Any]) -> None:
            self.extract_button.state(["!disabled"])
            items = result["items"]
            self.refresh_list(items[0]["id"] if items else None)
            self._notify_writing()
            self._report_batch(result)

        self.run_background(work, done)

    def _report_batch(self, result: dict[str, Any]) -> None:
        title = self.t("characters.extract")
        total = int(result.get("articles_total", 0))
        count = len(result.get("items", []))
        failed = [entry for entry in result.get("articles", []) if entry.get("error")]
        missing = result.get("missing", [])
        if not failed and not missing:
            messagebox.showinfo(
                title,
                self.t("characters.batchDone").format(articles=total, count=count),
                parent=self,
            )
            return
        lines = [f"{entry['title']}: {entry['error']}" for entry in failed[:5]]
        remaining = len(failed) - len(lines)
        if remaining > 0:
            lines.append(self.t("characters.batchMoreFailures").format(count=remaining))
        if missing:
            lines.append(
                self.t("characters.batchMissing").format(
                    ids=", ".join(str(item) for item in missing[:5])
                )
            )
        messagebox.showwarning(
            title,
            self.t("characters.batchPartial").format(
                articles=total,
                count=count,
                failed=len(failed) + len(missing),
                details="\n".join(lines),
            ),
            parent=self,
        )
