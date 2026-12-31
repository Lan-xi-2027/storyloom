"""Native article library and chapter editor."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any

from storyloom.security import MAX_IMPORT_BYTES
from storyloom.services.articles import MAX_IMPORT_FILES, decode_text, import_title

from .widgets import (
    COLORS,
    FONT_FAMILY,
    Card,
    Page,
    get_text,
    labeled_text,
    section_title,
    set_text,
)


class ArticlesPage(Page):
    def _build(self) -> None:
        self.current: dict[str, Any] | None = None
        self.chapter_id: int | None = None
        self.heading(self.t("nav.library"), self.t("library.subtitle"))
        panes = ttk.Panedwindow(self, orient="horizontal")
        panes.pack(fill="both", expand=True)
        left_card = Card(panes, padding=14, width=310)
        left_card.pack_propagate(False)
        right_card = Card(panes, padding=20)
        panes.add(left_card, weight=0)
        panes.add(right_card, weight=1)
        left = left_card.body
        right = right_card.body

        list_header = tk.Frame(left, background=COLORS["surface"])
        list_header.pack(fill="x")
        section_title(list_header, self.t("library.articles")).pack(side="left")
        self.count_label = ttk.Label(list_header, text="", style="CardMuted.TLabel")
        self.count_label.pack(side="right")
        search_row = tk.Frame(left, background=COLORS["surface"])
        search_row.pack(fill="x", pady=(10, 12))
        ttk.Button(search_row, text=self.t("common.search"), command=self.refresh_list).pack(
            side="right"
        )
        self.search = ttk.Entry(search_row, width=10)
        self.search.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.search.bind("<Return>", lambda _event: self.refresh_list())
        actions = tk.Frame(left, background=COLORS["surface"])
        actions.pack(fill="x", pady=(0, 12))
        ttk.Button(
            actions, text=self.t("library.new"), style="Accent.TButton", command=self.new_article
        ).pack(fill="x")
        ttk.Button(actions, text=self.t("common.import"), command=self.import_article).pack(
            fill="x", pady=(8, 0)
        )
        self.import_many_button = ttk.Button(
            actions, text=self.t("library.importMany"), command=self.import_articles
        )
        self.import_many_button.pack(fill="x", pady=(8, 0))
        tree_frame = tk.Frame(left, background=COLORS["surface"])
        tree_frame.pack(fill="both", expand=True)
        scrollbar = ttk.Scrollbar(tree_frame, orient="vertical")
        self.tree = ttk.Treeview(
            tree_frame, show="tree", selectmode="browse", yscrollcommand=scrollbar.set
        )
        scrollbar.configure(command=self.tree.yview)
        scrollbar.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.select_item)

        top_actions = tk.Frame(right, background=COLORS["surface"])
        top_actions.pack(fill="x", pady=(0, 14))
        ttk.Button(
            top_actions, text=self.t("common.save"), style="Accent.TButton", command=self.save
        ).pack(side="left")
        ttk.Button(top_actions, text=self.t("library.chapter"), command=self.add_chapter).pack(
            side="left", padx=(6, 0)
        )
        ttk.Button(
            top_actions, text=self.t("common.delete"), style="Danger.TButton", command=self.delete
        ).pack(side="right")
        secondary_actions = tk.Frame(right, background=COLORS["surface"])
        secondary_actions.pack(fill="x", pady=(0, 14))
        ttk.Button(
            secondary_actions, text=self.t("library.useWriting"), command=self.to_writing
        ).pack(side="left")
        ttk.Button(
            secondary_actions, text=self.t("library.usePrompts"), command=self.to_prompts
        ).pack(side="left", padx=(6, 0))
        ttk.Label(right, text=self.t("common.title"), style="CardLabel.TLabel").pack(
            anchor="w", pady=(0, 5)
        )
        self.title = ttk.Entry(right, font=(FONT_FAMILY, 13, "bold"))
        self.title.pack(fill="x", pady=(0, 12))
        _frame, self.content = labeled_text(right, self.t("common.content"), height=22)
        _frame.pack(fill="both", expand=True)
        self.refresh_list()

    def refresh_list(self, select_id: int | None = None) -> None:
        self.tree.delete(*self.tree.get_children())
        query = self.search.get().strip()
        count = 0
        for article in self.runtime.articles.list(query):
            node = f"article:{article['id']}"
            self.tree.insert("", "end", node, text=article["title"])
            count += 1
            full = self.runtime.articles.get(article["id"])
            for chapter in full["chapters"] if full else []:
                self.tree.insert(
                    node, "end", f"chapter:{chapter['id']}", text=f"  {chapter['title']}"
                )
        self.count_label.configure(text=self.t("library.count").format(count=count))
        if select_id:
            node = f"article:{select_id}"
            if self.tree.exists(node):
                self.tree.selection_set(node)
                self.tree.see(node)

    def new_article(self) -> None:
        title = simpledialog.askstring(self.t("library.new"), self.t("common.title"), parent=self)
        if not title or not title.strip():
            return
        article = self.runtime.articles.create(title.strip())
        self.refresh_list(article["id"])
        self.load_article(article["id"])

    def import_article(self) -> None:
        filename = filedialog.askopenfilename(
            parent=self,
            filetypes=[("Text documents", "*.md *.txt *.docx *.docm"), ("All files", "*.*")],
        )
        if not filename:
            return
        try:
            path = Path(filename)
            if path.stat().st_size > 10 * 1024 * 1024:
                raise ValueError("Text imports are limited to 10 MiB.")
            content, fmt = decode_text(path.read_bytes(), path.name)
            article = self.runtime.articles.create(import_title(path.name, content), content, fmt)
        except (OSError, ValueError) as exc:
            self.app.show_error(str(exc))
            return
        self.refresh_list(article["id"])
        self.load_article(article["id"])

    def import_articles(self) -> None:
        filenames = filedialog.askopenfilenames(
            parent=self,
            filetypes=[("Text documents", "*.md *.txt *.docx *.docm"), ("All files", "*.*")],
        )
        if not filenames:
            return
        if len(filenames) > MAX_IMPORT_FILES:
            self.app.show_error(self.t("library.importTooMany").format(limit=MAX_IMPORT_FILES))
            return
        files: list[tuple[str, bytes]] = []
        failed: list[dict[str, str]] = []
        for filename in filenames:
            path = Path(filename)
            try:
                if path.stat().st_size > MAX_IMPORT_BYTES:
                    failed.append(
                        {
                            "filename": path.name,
                            "error": self.t("library.importTooLarge").format(
                                limit=MAX_IMPORT_BYTES // (1024 * 1024)
                            ),
                        }
                    )
                    continue
                files.append((path.name, path.read_bytes()))
            except OSError as exc:
                failed.append({"filename": path.name, "error": str(exc)})
        imported: list[dict[str, Any]] = []
        if files:
            result = self.runtime.articles.import_files(files)
            imported = result["imported"]
            failed.extend(result["failed"])
        if imported:
            self.refresh_list(imported[0]["id"])
            self.load_article(imported[0]["id"])
        self._report_import(imported, failed)

    def _report_import(self, imported: list[dict[str, Any]], failed: list[dict[str, str]]) -> None:
        title = self.t("library.importMany")
        if not failed:
            messagebox.showinfo(
                title,
                self.t("library.importDone").format(count=len(imported)),
                parent=self,
            )
            return
        lines = [f"{item['filename']}: {item['error']}" for item in failed[:5]]
        remaining = len(failed) - len(lines)
        if remaining > 0:
            lines.append(self.t("library.importMoreFailures").format(count=remaining))
        messagebox.showwarning(
            title,
            self.t("library.importPartial").format(
                imported=len(imported),
                failed=len(failed),
                details="\n".join(lines),
            ),
            parent=self,
        )

    def select_item(self, _event: tk.Event | None = None) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        kind, raw_id = selection[0].split(":", 1)
        if kind == "article":
            self.load_article(int(raw_id))
        else:
            chapter = self.runtime.database.fetch_one(
                "SELECT * FROM chapters WHERE id = ?", (int(raw_id),)
            )
            if chapter:
                self.load_article(chapter["article_id"], chapter)

    def load_article(self, article_id: int, chapter: dict[str, Any] | None = None) -> None:
        self.current = self.runtime.articles.get(article_id)
        self.chapter_id = chapter["id"] if chapter else None
        if not self.current:
            return
        selected = chapter or self.current
        self.title.delete(0, "end")
        self.title.insert(0, selected["title"])
        set_text(self.content, selected["content"])

    def save(self) -> None:
        title = self.title.get().strip()
        if not title:
            self.app.show_error(self.t("common.title"))
            return
        if self.chapter_id:
            self.runtime.articles.update_chapter(self.chapter_id, title, get_text(self.content))
            article_id = self.current["id"] if self.current else None
            self.chapter_id = None
        elif self.current:
            article_id = self.current["id"]
            self.runtime.articles.update(article_id, title, get_text(self.content))
        else:
            article_id = self.runtime.articles.create(title, get_text(self.content))["id"]
        self.refresh_list(article_id)
        self.app.set_status(self.t("library.saved"))

    def delete(self) -> None:
        if not self.current:
            return
        if not messagebox.askyesno(
            self.t("common.delete"), self.t("common.confirmDelete"), parent=self
        ):
            return
        if self.chapter_id:
            self.runtime.articles.delete_chapter(self.chapter_id)
        else:
            self.runtime.articles.delete(self.current["id"])
        article_id = self.current["id"]
        self.current = None
        self.chapter_id = None
        self.title.delete(0, "end")
        set_text(self.content, "")
        self.refresh_list(article_id)

    def add_chapter(self) -> None:
        if not self.current:
            self.app.show_error(self.t("library.select"))
            return
        title = simpledialog.askstring(
            self.t("library.chapter"), self.t("common.title"), parent=self
        )
        if not title or not title.strip():
            return
        chapter = self.runtime.articles.add_chapter(self.current["id"], title.strip(), "")
        self.refresh_list(self.current["id"])
        self.load_article(self.current["id"], chapter)

    def to_writing(self) -> None:
        self.app.pages["writing"].set_source(get_text(self.content), self.current)
        self.app.show_page("writing")

    def to_prompts(self) -> None:
        self.app.pages["prompts"].set_source(get_text(self.content), self.current)
        self.app.show_page("prompts")
