"""Native article library and chapter editor."""

from __future__ import annotations

import contextlib
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any

from storyloom.security import MAX_IMPORT_BYTES
from storyloom.services.articles import MAX_IMPORT_FILES, decode_text, import_title

from .rich_editor import RichEditor
from .widgets import (
    COLORS,
    FONT_FAMILY,
    Card,
    Page,
    section_title,
)


class ArticlesPage(Page):
    # Autosave tuning: persist shortly after typing pauses, and never let a long
    # uninterrupted burst go unsaved for more than AUTOSAVE_MAX_WAIT_SECONDS.
    AUTOSAVE_IDLE_SECONDS = 0.9
    AUTOSAVE_MAX_WAIT_SECONDS = 5.0
    AUTOSAVE_POLL_MS = 300

    def _build(self) -> None:
        self.current: dict[str, Any] | None = None
        self.chapter_id: int | None = None
        self._current_node: str | None = None
        self._pending_programmatic: str | None = None
        self._loading_title = False
        self._autosave_job: str | None = None
        self._autosave_first_change: float | None = None
        self._autosave_last_change = 0.0
        self._autosave_saving = False
        self._autosave_waiting_title = False
        self._saved_markup = ""
        self._saved_title = ""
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
        self.search.bind("<Escape>", lambda _event: self._clear_search())
        actions = tk.Frame(left, background=COLORS["surface"])
        actions.pack(fill="x", pady=(0, 12))
        ttk.Button(
            actions,
            text="+ " + self.t("library.new"),
            style="Accent.TButton",
            command=self.new_article,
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
        self.tree.tag_configure("article", font=(FONT_FAMILY, 10))
        self.tree.tag_configure("chapter", font=(FONT_FAMILY, 9), foreground=COLORS["muted"])
        self.tree.bind("<<TreeviewSelect>>", self.select_item)
        self.empty_label = tk.Label(
            tree_frame,
            text=self.t("library.emptyHint"),
            background=COLORS["surface"],
            foreground=COLORS["subtle"],
            wraplength=220,
            justify="center",
            font=(FONT_FAMILY, 9),
        )

        top_actions = tk.Frame(right, background=COLORS["surface"])
        top_actions.pack(fill="x", pady=(0, 10))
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
        secondary_actions.pack(fill="x", pady=(0, 12))
        ttk.Button(
            secondary_actions, text=self.t("library.useWriting"), command=self.to_writing
        ).pack(side="left")
        ttk.Button(
            secondary_actions, text=self.t("library.usePrompts"), command=self.to_prompts
        ).pack(side="left", padx=(6, 0))
        ttk.Label(right, text=self.t("common.title"), style="CardLabel.TLabel").pack(
            anchor="w", pady=(0, 5)
        )
        self.title_var = tk.StringVar()
        self.title = ttk.Entry(right, textvariable=self.title_var, font=(FONT_FAMILY, 13, "bold"))
        self.title.pack(fill="x", pady=(0, 4))
        self.title_var.trace_add("write", self._on_title_changed)
        self.meta_label = tk.Label(
            right,
            text="",
            background=COLORS["surface"],
            foreground=COLORS["subtle"],
            font=(FONT_FAMILY, 9),
            anchor="w",
        )
        self.meta_label.pack(fill="x", pady=(0, 10))
        ttk.Label(right, text=self.t("common.content"), style="CardLabel.TLabel").pack(
            anchor="w", pady=(0, 6)
        )
        self.editor = RichEditor(
            right,
            t=self.t,
            data_dir=self.runtime.data_dir,
            height=18,
            on_status=self.app.set_status,
            on_change=self._on_editor_change,
            library_images=self._library_images,
        )
        self.editor.pack(fill="both", expand=True)
        self.content = self.editor.text
        self.refresh_list()

    def _library_images(self) -> list[dict[str, Any]]:
        return self.runtime.images.list()

    def _clear_search(self) -> None:
        self.search.delete(0, "end")
        self.refresh_list()

    def has_unsaved(self) -> bool:
        return bool(getattr(self.editor, "dirty", False))

    def confirm_leave(self) -> bool:
        """Flush pending edits automatically; only prompt when autosave cannot."""
        if not self.editor.dirty:
            return True
        if self.autosave_now():
            return True
        return self._confirm_leave()

    def flush_autosave(self) -> bool:
        """Persist pending edits right now without any dialog (used on page switches)."""
        if not self.editor.dirty:
            return True
        return self.autosave_now()

    # -- autosave ---------------------------------------------------------------
    def _on_editor_change(self, dirty: bool) -> None:
        """Called by the editor on every edit and whenever the dirty flag flips."""
        if not dirty:
            self._reset_autosave()
            return
        if self.current is None or self._loading_title:
            return
        now = time.monotonic()
        if self._autosave_first_change is None:
            self._autosave_first_change = now
        self._autosave_last_change = now
        self._schedule_autosave()

    def _schedule_autosave(self, delay_ms: int | None = None) -> None:
        if self._autosave_job is not None or self._closed:
            return
        with contextlib.suppress(tk.TclError):
            self._autosave_job = self.after(
                delay_ms if delay_ms is not None else self.AUTOSAVE_POLL_MS,
                self._autosave_tick,
            )

    def _reset_autosave(self) -> None:
        self._autosave_first_change = None
        self._autosave_last_change = 0.0
        self._autosave_waiting_title = False
        if self._autosave_job is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(self._autosave_job)
            self._autosave_job = None

    def _autosave_tick(self) -> None:
        self._autosave_job = None
        if self._closed or self.current is None or not self.editor.dirty:
            self._autosave_first_change = None
            return
        if self._autosave_saving:
            self._schedule_autosave(200)
            return
        now = time.monotonic()
        first = self._autosave_first_change if self._autosave_first_change is not None else now
        idle = now - self._autosave_last_change
        if idle >= self.AUTOSAVE_IDLE_SECONDS or now - first >= self.AUTOSAVE_MAX_WAIT_SECONDS:
            self.autosave_now()
        else:
            self._schedule_autosave()

    def autosave_now(self) -> bool:
        """Silently persist the open article/chapter. Never shows a modal dialog."""
        if self.current is None or not self.editor.dirty:
            self._reset_autosave()
            return True
        if self._autosave_saving:
            return False
        if not self.title.get().strip():
            if not self._autosave_waiting_title:
                self._autosave_waiting_title = True
                self.app.set_status(self.t("library.autosaveNeedTitle"))
            self._schedule_autosave(self.AUTOSAVE_POLL_MS)
            return False
        self._autosave_saving = True
        try:
            saved = self._persist(autosave=True)
        finally:
            self._autosave_saving = False
        if saved:
            self._reset_autosave()
        else:
            self._schedule_autosave(self.AUTOSAVE_POLL_MS * 2)
        return saved

    def refresh_list(self, select_id: int | str | None = None) -> None:
        self.tree.delete(*self.tree.get_children())
        query = self.search.get().strip()
        articles = self.runtime.articles_tree(query)
        for article in articles:
            node = f"article:{article['id']}"
            self.tree.insert("", "end", node, text=article["title"], tags=("article",))
            for chapter in article["chapters"]:
                self.tree.insert(
                    node,
                    "end",
                    f"chapter:{chapter['id']}",
                    text=f"  {chapter['title']}",
                    tags=("chapter",),
                )
        self.count_label.configure(text=self.t("library.count").format(count=len(articles)))
        if articles:
            self.empty_label.place_forget()
        else:
            self.empty_label.place(relx=0.5, rely=0.28, anchor="center")
        if select_id is not None:
            node = select_id if isinstance(select_id, str) else f"article:{select_id}"
        else:
            node = self._current_node
        if node and self.tree.exists(node) and self.tree.selection() != (node,):
            self._pending_programmatic = node
            self.tree.selection_set(node)
            self.tree.see(node)

    def reload_if_clean(self, *, force: bool = False) -> None:
        """Reload the open article after external edits when nothing is unsaved."""
        if self._current_node is None:
            return
        if self.has_unsaved() and not force:
            return
        if not self._node_exists(self._current_node):
            self._clear_editor()
            return
        if not force and self._editor_matches_storage():
            return
        self._load_node(self._current_node)

    def force_reload(self) -> None:
        """Reload the open node unconditionally (used after restoring a backup)."""
        self.reload_if_clean(force=True)

    def _node_exists(self, node: str) -> bool:
        try:
            kind, raw_id = node.split(":", 1)
            identifier = int(raw_id)
        except (ValueError, AttributeError):
            return False
        if kind == "article":
            return self.runtime.articles.get(identifier) is not None
        if kind == "chapter":
            return (
                self.runtime.database.fetch_one(
                    "SELECT id FROM chapters WHERE id = ?", (identifier,)
                )
                is not None
            )
        return False

    def _on_title_changed(self, *_args: Any) -> None:
        if self._loading_title or self.current is None:
            return
        self.editor.mark_dirty()

    def _editor_matches_storage(self) -> bool:
        """True when the editor already equals what is stored (no reload needed)."""
        if self.current is None:
            return False
        try:
            kind, raw_id = (self._current_node or "").split(":", 1)
            identifier = int(raw_id)
        except (ValueError, AttributeError):
            return False
        stored: dict[str, Any] | None
        if kind == "chapter":
            stored = self.runtime.database.fetch_one(
                "SELECT title, content FROM chapters WHERE id = ?", (identifier,)
            )
        else:
            stored = self.runtime.database.fetch_one(
                "SELECT title, content FROM articles WHERE id = ?", (identifier,)
            )
        if stored is None:
            return False
        return (
            str(stored.get("title") or "") == self.title.get().strip()
            and str(stored.get("content") or "") == self.editor.dump_content()
        )

    def _confirm_leave(self) -> bool:
        if not self.editor.dirty:
            return True
        answer = messagebox.askyesnocancel(
            self.t("editor.unsavedTitle"), self.t("editor.unsavedPrompt"), parent=self
        )
        if answer is None:
            return False
        if answer:
            return self.save()
        return True

    def _restore_selection(self) -> None:
        if self._current_node and self.tree.exists(self._current_node):
            self._pending_programmatic = self._current_node
            self.tree.selection_set(self._current_node)
            self.tree.see(self._current_node)

    def _clear_editor(self) -> None:
        self._reset_autosave()
        self.current = None
        self.chapter_id = None
        self._current_node = None
        self._loading_title = True
        try:
            self.title.delete(0, "end")
        finally:
            self._loading_title = False
        self.editor.load("")
        self._update_meta(None)

    def new_article(self) -> None:
        if not self.confirm_leave():
            return
        title = simpledialog.askstring(self.t("library.new"), self.t("common.title"), parent=self)
        if not title or not title.strip():
            return
        article = self.runtime.articles.create(title.strip())
        self.refresh_list(article["id"])
        self.load_article(article["id"])
        self.editor.focus_editor()

    def import_article(self) -> None:
        if not self.confirm_leave():
            return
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
        if not self.confirm_leave():
            return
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
        node = selection[0]
        if node == self._pending_programmatic:
            self._pending_programmatic = None
            if node == self._current_node:
                return
            if not self.winfo_ismapped():
                return
            if self.editor.dirty:
                self._restore_selection()
                return
            self._load_node(node)
            return
        if node == self._current_node:
            return
        if not self.confirm_leave():
            self._restore_selection()
            return
        self._load_node(node)

    def _load_node(self, node: str) -> None:
        try:
            kind, raw_id = node.split(":", 1)
            identifier = int(raw_id)
        except (ValueError, AttributeError):
            return
        if kind == "article":
            if not self.load_article(identifier, node=node):
                self.app.set_status(self.t("library.missing"))
        elif kind == "chapter":
            chapter = self.runtime.database.fetch_one(
                "SELECT * FROM chapters WHERE id = ?", (identifier,)
            )
            if chapter and self.load_article(chapter["article_id"], chapter, node=node):
                return
            self._clear_editor()
            self.app.set_status(self.t("library.missing"))

    def load_article(
        self, article_id: int, chapter: dict[str, Any] | None = None, *, node: str | None = None
    ) -> bool:
        article = self.runtime.articles.get(article_id)
        if not article:
            self._clear_editor()
            return False
        self._reset_autosave()
        self.current = article
        self.chapter_id = chapter["id"] if chapter else None
        selected = chapter or article
        self._current_node = node or (
            f"chapter:{chapter['id']}" if chapter else f"article:{article_id}"
        )
        self._loading_title = True
        try:
            self.title.delete(0, "end")
            self.title.insert(0, selected["title"])
        finally:
            self._loading_title = False
        self.editor.load(selected["content"])
        self._saved_markup = str(selected.get("content") or "")
        self._saved_title = str(selected.get("title") or "")
        self._update_meta(selected)
        return True

    def _update_meta(self, selected: dict[str, Any] | None = None) -> None:
        if not self.current or selected is None:
            self.meta_label.configure(text="")
            return
        fmt = str(self.current.get("format") or "markdown").upper()
        stamp = str(selected.get("updated_at") or "")[:16].replace("T", " ")
        pieces = [self.t("library.formatLabel").format(format=fmt)]
        if stamp:
            pieces.append(self.t("library.updatedAt").format(time=stamp))
        self.meta_label.configure(text="   ·   ".join(pieces))

    def save(self) -> bool:
        """Manual save (Ctrl+S / Save button): validates and reports errors."""
        return self._persist(autosave=False)

    def _persist(self, *, autosave: bool = False) -> bool:
        title = self.title.get().strip()
        if not title:
            if autosave:
                self.app.set_status(self.t("library.autosaveNeedTitle"))
            else:
                self.app.show_error(self.t("common.title"))
            return False
        markup = self.editor.dump_content()
        selected: dict[str, Any] | None = None
        if self.chapter_id:
            updated = self.runtime.articles.update_chapter(self.chapter_id, title, markup)
            if updated is None:
                if autosave:
                    self.app.set_status(self.t("library.autosaveFailed"))
                else:
                    self.app.show_error(self.t("library.missing"))
                return False
            article_id = self.current["id"] if self.current else None
            self.current = self.runtime.articles.get(article_id) if article_id else None
            selected = updated
        elif self.current:
            article_id = self.current["id"]
            updated = self.runtime.articles.update(article_id, title, markup)
            if updated is None:
                if autosave:
                    self.app.set_status(self.t("library.autosaveFailed"))
                else:
                    self.app.show_error(self.t("library.missing"))
                return False
            self.current = updated
            selected = updated
        else:
            article = self.runtime.articles.create(title, markup)
            article_id = article["id"]
            self.current = article
            self._current_node = f"article:{article_id}"
            selected = self.runtime.articles.get(article_id)
            self._saved_markup = markup
            self._saved_title = title
        self._saved_markup = markup
        self._saved_title = title
        self.editor.mark_saved()
        self._update_meta(selected)
        self.refresh_list(self._current_node)
        if autosave:
            self.app.set_status(self.t("library.autosaved").format(time=time.strftime("%H:%M:%S")))
        else:
            self.app.set_status(self.t("library.saved"))
        return True

    def delete(self) -> None:
        if not self.current:
            return
        if not messagebox.askyesno(
            self.t("common.delete"), self.t("common.confirmDelete"), parent=self
        ):
            return
        article_id = self.current["id"]
        if self.chapter_id:
            self.runtime.articles.delete_chapter(self.chapter_id)
        else:
            self.runtime.articles.delete(article_id)
        self._clear_editor()
        self.refresh_list()

    def add_chapter(self) -> None:
        if not self.current:
            self.app.show_error(self.t("library.select"))
            return
        if not self.confirm_leave():
            return
        title = simpledialog.askstring(
            self.t("library.chapter"), self.t("common.title"), parent=self
        )
        if not title or not title.strip():
            return
        chapter = self.runtime.articles.add_chapter(self.current["id"], title.strip(), "")
        node = f"chapter:{chapter['id']}"
        self.refresh_list(node)
        self.load_article(self.current["id"], chapter, node=node)
        self.editor.focus_editor()

    def to_writing(self) -> None:
        self.app.pages["writing"].set_source(self.editor.plain_content(), self.current)
        self.app.show_page("writing")

    def to_prompts(self) -> None:
        self.app.pages["prompts"].set_source(self.editor.plain_content(), self.current)
        self.app.show_page("prompts")

    def on_show(self) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        node = selection[0]
        # Pending edits are auto-saved when leaving a page; only block when
        # autosave could not persist them (for example an empty title).
        if node != self._current_node and self.editor.dirty and not self.flush_autosave():
            self._restore_selection()
            return
        if node == self._pending_programmatic:
            self._pending_programmatic = None
        if node == self._current_node:
            return
        self._load_node(node)

    def close(self) -> None:
        self._reset_autosave()
        self.editor.close()
        super().close()
