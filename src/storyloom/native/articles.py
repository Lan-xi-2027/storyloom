"""Native article library and chapter editor."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any

from storyloom.services.articles import decode_text, import_title

from .widgets import Page, get_text, labeled_text, set_text


class ArticlesPage(Page):
    def _build(self) -> None:
        self.current: dict[str, Any] | None = None
        self.chapter_id: int | None = None
        self.heading(self.t("nav.library"), self.t("library.subtitle"))
        toolbar = ttk.Frame(self)
        toolbar.pack(fill="x", pady=(0, 12))
        ttk.Button(toolbar, text=self.t("library.new"), command=self.new_article).pack(side="left")
        ttk.Button(toolbar, text=self.t("common.import"), command=self.import_article).pack(
            side="left", padx=6
        )
        ttk.Button(
            toolbar, text=self.t("common.save"), style="Accent.TButton", command=self.save
        ).pack(side="left")
        ttk.Button(toolbar, text=self.t("common.delete"), command=self.delete).pack(
            side="left", padx=6
        )
        self.search = ttk.Entry(toolbar, width=24)
        self.search.pack(side="right")
        self.search.bind("<Return>", lambda _event: self.refresh_list())
        ttk.Button(toolbar, text=self.t("common.search"), command=self.refresh_list).pack(
            side="right", padx=(0, 6)
        )
        panes = ttk.Panedwindow(self, orient="horizontal")
        panes.pack(fill="both", expand=True)
        left = ttk.Frame(panes, width=250)
        right = ttk.Frame(panes, padding=(16, 0, 0, 0))
        panes.add(left, weight=0)
        panes.add(right, weight=1)
        ttk.Label(left, text=self.t("library.articles"), style="FieldLabel.TLabel").pack(anchor="w")
        self.tree = ttk.Treeview(left, show="tree", selectmode="browse")
        self.tree.pack(fill="both", expand=True, pady=(6, 10))
        self.tree.bind("<<TreeviewSelect>>", self.select_item)
        ttk.Button(left, text=self.t("library.chapter"), command=self.add_chapter).pack(fill="x")
        actions = ttk.Frame(right)
        actions.pack(fill="x", pady=(0, 8))
        ttk.Button(actions, text=self.t("library.useWriting"), command=self.to_writing).pack(
            side="left"
        )
        ttk.Button(actions, text=self.t("library.usePrompts"), command=self.to_prompts).pack(
            side="left", padx=6
        )
        title_frame = ttk.Frame(right)
        title_frame.pack(fill="x", pady=(0, 8))
        ttk.Label(title_frame, text=self.t("common.title"), style="FieldLabel.TLabel").pack(
            anchor="w", pady=(0, 4)
        )
        self.title = ttk.Entry(title_frame, font=("Microsoft YaHei UI", 12))
        self.title.pack(fill="x")
        _frame, self.content = labeled_text(right, self.t("common.content"), height=24)
        _frame.pack(fill="both", expand=True)
        self.refresh_list()

    def refresh_list(self, select_id: int | None = None) -> None:
        self.tree.delete(*self.tree.get_children())
        query = self.search.get().strip()
        for article in self.runtime.articles.list(query):
            node = f"article:{article['id']}"
            self.tree.insert("", "end", node, text=article["title"])
            full = self.runtime.articles.get(article["id"])
            for chapter in full["chapters"] if full else []:
                self.tree.insert(
                    node, "end", f"chapter:{chapter['id']}", text=f"  {chapter['title']}"
                )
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
            filetypes=[("Text documents", "*.md *.txt *.docx"), ("All files", "*.*")],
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
