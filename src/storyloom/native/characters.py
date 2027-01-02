"""Native character-profile workspace with LLM extraction from articles."""

from __future__ import annotations

import contextlib
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any

from .outfit import OutfitDialog
from .widgets import (
    COLORS,
    Card,
    Page,
    ScrollableFrame,
    get_text,
    section_title,
    set_text,
    text_widget,
)

TEXT_FIELDS = (
    "summary",
    "appearance",
    "outfit",
    "personality",
    "background",
    "relationships",
    "voice",
    "catchphrases",
    "notes",
)
LINE_FIELDS = ("name", "aliases", "role", "age", "gender")


class CharactersPage(Page):
    def _build(self) -> None:
        self.current: dict[str, Any] | None = None
        self.outfit_dialog: OutfitDialog | None = None
        self.characters: dict[str, dict[str, Any]] = {}
        self.field_holders: dict[str, tk.Frame] = {}
        self._search_job: str | None = None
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

        organize_bar = tk.Frame(self, background=COLORS["background"])
        organize_bar.pack(fill="x", pady=(0, 14))
        self.organize_button = ttk.Button(
            organize_bar, text=self.t("relations.organize"), command=self.organize_characters
        )
        self.organize_button.pack(side="left")
        self.allow_web = tk.BooleanVar(value=True)
        self.web_check = ttk.Checkbutton(
            organize_bar, text=self.t("relations.useWeb"), variable=self.allow_web
        )
        self.web_check.pack(side="left", padx=(10, 0))
        self.outfit_button = ttk.Button(
            organize_bar,
            text=self.t("characters.outfitAi"),
            style="Accent.TButton",
            command=self.open_outfit_dialog,
        )
        self.outfit_button.pack(side="right")

        panes = ttk.Panedwindow(self, orient="horizontal")
        panes.pack(fill="both", expand=True)
        left_card = Card(panes, padding=14, width=300)
        left_card.pack_propagate(False)
        right_card = Card(panes, padding=18)
        panes.add(left_card, weight=0)
        panes.add(right_card, weight=1)
        left = left_card.body
        right = right_card.body

        list_header = tk.Frame(left, background=COLORS["surface"])
        list_header.pack(fill="x")
        section_title(list_header, self.t("characters.list")).pack(side="left")
        self.count_label = ttk.Label(list_header, text="", style="CardMuted.TLabel")
        self.count_label.pack(side="right")
        self.search = ttk.Entry(left, width=18)
        self.search.pack(fill="x", pady=(10, 10))
        self.search.bind("<Return>", self._search_now)
        self.search.bind("<KeyRelease>", self._queue_search)
        ttk.Label(
            left, text=self.t("characters.hint"), style="CardMuted.TLabel", wraplength=240
        ).pack(side="bottom", anchor="w", pady=(10, 0))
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

        tabs = ttk.Notebook(right)
        tabs.pack(fill="both", expand=True)
        self.tabs = tabs
        self.form_scrolls: list[ScrollableFrame] = []
        tab_bodies: list[tk.Frame] = []
        for label_key in ("characters.tabBasics", "characters.tabLook", "characters.tabStory"):
            tab = tk.Frame(tabs, background=COLORS["surface"])
            tabs.add(tab, text=self.t(label_key))
            scroll = ScrollableFrame(tab, background=COLORS["surface"])
            scroll.pack(fill="both", expand=True)
            self.form_scrolls.append(scroll)
            tab_bodies.append(scroll.inner)
        tabs.bind("<<NotebookTabChanged>>", self._on_tab_changed)
        basics, look, story = tab_bodies

        self.fields: dict[str, tk.Text] = {}
        lines = tk.Frame(basics, background=COLORS["surface"])
        lines.pack(fill="x", padx=(0, 8))
        self.name = self._line(lines, "characters.name")
        self.aliases = self._line(lines, "characters.aliases")
        self.role = self._line(lines, "characters.role")
        self.age = self._line(lines, "characters.age")
        self.gender = self._line(lines, "characters.gender")
        self._text_into(basics, "characters.summary", "summary", height=4)
        self._text_into(basics, "characters.voice", "voice", height=3)
        self._text_into(basics, "characters.catchphrases", "catchphrases", height=3)
        self._text_into(
            look,
            "characters.appearance",
            "appearance",
            height=7,
            hint_key="characters.appearanceHint",
        )
        self._text_into(
            look,
            "characters.outfit",
            "outfit",
            height=7,
            hint_key="characters.outfitHint",
        )
        self._text_into(look, "characters.personality", "personality", height=7)
        self._text_into(story, "characters.background", "background", height=6)
        self._text_into(story, "characters.relationships", "relationships", height=5)
        self._text_into(story, "characters.notes", "notes", height=4)
        for body in (basics, look, story):
            tk.Frame(body, height=14, background=COLORS["surface"]).pack(fill="x")
        self.refresh_list()
        self.after_idle(self._refresh_scrollregions)

    def _line(self, parent: tk.Frame, key: str) -> ttk.Entry:
        row = tk.Frame(parent, background=COLORS["surface"])
        row.pack(fill="x", pady=5)
        ttk.Label(row, text=self.t(key), style="CardLabel.TLabel", width=12).pack(side="left")
        widget = ttk.Entry(row)
        widget.pack(side="left", fill="x", expand=True)
        return widget

    def _text_into(
        self,
        parent: tk.Frame,
        label_key: str,
        field: str,
        *,
        height: int,
        hint_key: str | None = None,
    ) -> None:
        holder = tk.Frame(parent, background=COLORS["surface"])
        holder.pack(fill="x", expand=False, pady=5, padx=(0, 8))
        ttk.Label(holder, text=self.t(label_key), style="CardLabel.TLabel").pack(
            anchor="w", pady=(0, 4)
        )
        widget = text_widget(holder, height=height)
        widget.pack(fill="x", expand=False)
        self.fields[field] = widget
        self.field_holders[field] = holder
        if hint_key:
            ttk.Label(
                holder,
                text=self.t(hint_key),
                style="CardMuted.TLabel",
                wraplength=620,
                justify="left",
            ).pack(anchor="w", pady=(4, 0))

    def open_outfit_dialog(self) -> OutfitDialog | None:
        """Open the AI outfit dialog for the character currently in the form."""
        if not self.name.get().strip():
            messagebox.showwarning(
                self.t("characters.outfitAi"),
                self.t("characters.outfitNeedName"),
                parent=self,
            )
            with contextlib.suppress(tk.TclError):
                self.name.focus_set()
            return None
        dialog = OutfitDialog(self, self.candidate())
        self.outfit_dialog = dialog
        return dialog

    def apply_outfit(self, text: str) -> bool:
        """Write generated text into the outfit field, save the profile and show the Look tab."""
        set_text(self.fields["outfit"], text or "")
        with contextlib.suppress(tk.TclError):
            self.tabs.select(1)
            self.fields["outfit"].see("1.0")
        self._refresh_scrollregions()
        with contextlib.suppress(tk.TclError):
            self.update_idletasks()
            scroll = self.form_scrolls[1]
            scroll.scroll_to_widget(self.field_holders.get("outfit", self.fields["outfit"]))
        if not self.save():
            return False
        self.app.set_status(self.t("characters.outfitApplied"))
        with contextlib.suppress(tk.TclError):
            self.after_idle(self._refresh_scrollregions)
        return True

    def _on_tab_changed(self, _event: tk.Event | None = None) -> None:
        index = -1
        with contextlib.suppress(tk.TclError):
            index = self.tabs.index(self.tabs.select())
        if 0 <= index < len(self.form_scrolls):
            self.form_scrolls[index].refresh()

    def _refresh_scrollregions(self) -> None:
        for scroll in self.form_scrolls:
            scroll.refresh()

    def _search_now(self, _event: tk.Event | None = None) -> str:
        self._cancel_search_job()
        self.refresh_list()
        return "break"

    def _queue_search(self, event: tk.Event | None = None) -> None:
        if event is not None and event.keysym in {"Return", "Escape", "Tab", "Up", "Down"}:
            return
        self._cancel_search_job()
        with contextlib.suppress(tk.TclError):
            self._search_job = self.after(220, self._search_now)

    def _cancel_search_job(self) -> None:
        if self._search_job is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(self._search_job)
            self._search_job = None

    def on_show(self) -> None:
        self.refresh_list()
        self._refresh_scrollregions()

    def _rows(self, query: str) -> list[dict[str, Any]]:
        lister = getattr(self.runtime, "character_briefs", None)
        if callable(lister):
            return list(lister(query))
        return list(self.runtime.characters.list(query))

    def refresh_list(self, select_id: int | None = None) -> None:
        self.tree.delete(*self.tree.get_children())
        self.characters = {}
        for character in self._rows(self.search.get().strip()):
            node = str(character["id"])
            self.characters[node] = character
            role = character.get("role") or ""
            label = f"{character['name']}  ·  {role}" if role else character["name"]
            self.tree.insert("", "end", node, text=label)
        self.count_label.configure(
            text=self.t("characters.count").format(count=len(self.characters))
        )
        if select_id is not None and self.tree.exists(str(select_id)):
            self.tree.selection_set(str(select_id))
            self.tree.see(str(select_id))

    def reload_current(self) -> None:
        """Reload the open form when its stored profile changed elsewhere."""
        if not self.current:
            return
        updated = self.runtime.characters.get(int(self.current["id"]))
        if updated and updated != self.current:
            self.load(updated)

    def close(self) -> None:
        self._cancel_search_job()
        super().close()

    def select_character(self, _event: tk.Event | None = None) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        character = self.runtime.characters.get(int(selection[0]))
        if character:
            self.load(character)

    def load(self, character: dict[str, Any]) -> None:
        self.current = character
        for field in LINE_FIELDS:
            entry = getattr(self, field)
            entry.delete(0, "end")
            entry.insert(0, character.get(field, "") or "")
        for field in TEXT_FIELDS:
            set_text(self.fields[field], character.get(field, "") or "")

    def clear_form(self) -> None:
        self.current = None
        self.tree.selection_remove(self.tree.selection())
        for field in LINE_FIELDS:
            getattr(self, field).delete(0, "end")
        for field in TEXT_FIELDS:
            set_text(self.fields[field], "")
        self.name.focus_set()

    def candidate(self) -> dict[str, Any]:
        data = {field: getattr(self, field).get().strip() for field in LINE_FIELDS}
        for field in TEXT_FIELDS:
            data[field] = get_text(self.fields[field]).strip()
        return data

    def save(self) -> bool:
        data = self.candidate()
        if not data["name"]:
            self.app.show_error(self.t("characters.name"))
            return False
        try:
            if self.current:
                result = self.runtime.characters.update(self.current["id"], data)
            else:
                result = self.runtime.characters.create(data)
        except Exception as exc:
            self.app.show_error(str(exc))
            return False
        if result:
            self.load(result)
            self.refresh_list(result["id"])
            self._notify_writing()
            self._notify_relations()
            self.app.set_status(self.t("characters.saved"))
            return True
        self.app.show_error(self.t("characters.missing"))
        return False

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
        self._notify_relations()
        self.app.set_status(self.t("characters.deleted"))

    def _notify_writing(self) -> None:
        writing = self.app.pages.get("writing")
        if writing is not None:
            writing.refresh_characters()

    def _notify_relations(self) -> None:
        relations = self.app.pages.get("relations")
        if relations is not None:
            relations.refresh()

    def organize_characters(self) -> None:
        self.organize_button.state(["disabled"])
        use_web = bool(self.allow_web.get())

        def work() -> dict[str, Any]:
            return self.runtime.organize_characters(use_web=use_web)

        def done(result: dict[str, Any]) -> None:
            self.organize_button.state(["!disabled"])
            self.apply_organize(result)

        self.run_background(
            work, done, failed=lambda _exc: self.organize_button.state(["!disabled"])
        )

    def apply_organize(self, result: dict[str, Any]) -> int:
        groups = list(result.get("groups") or [])
        if not groups:
            messagebox.showinfo(
                self.t("relations.organizeTitle"),
                self.t("relations.organizeNone"),
                parent=self,
            )
            return 0
        details = "\n".join(
            self.t("relations.organizeDetail").format(
                keep=str(group.get("keep_name") or ""),
                merge="\u3001".join(str(name) for name in (group.get("merge_names") or [])),
                reason=str(group.get("reason") or "").strip(),
            )
            for group in groups
        )
        if not messagebox.askyesno(
            self.t("relations.organizeTitle"),
            self.t("relations.organizeConfirm").format(count=len(groups), details=details),
            parent=self,
        ):
            return 0
        merged_groups = 0
        removed = 0
        for group in groups:
            try:
                merged = self.runtime.merge_characters(
                    int(group["keep_id"]),
                    [int(value) for value in (group.get("merge_ids") or [])],
                )
            except ValueError as exc:
                self.app.show_error(str(exc))
                break
            merged_groups += 1
            removed += len(merged.get("merged_ids") or [])
        self.refresh_list()
        if self.current:
            updated = self.runtime.characters.get(self.current["id"])
            if updated:
                self.load(updated)
            else:
                self.clear_form()
        self._notify_writing()
        self._notify_relations()
        self.app.set_status(
            self.t("relations.organizeMerged").format(groups=merged_groups, removed=removed)
        )
        return removed

    def choose_articles(self) -> None:
        articles = self.runtime.articles.list()
        if not articles:
            self.app.show_error(self.t("characters.noArticle"))
            return
        dialog = tk.Toplevel(self)
        dialog.title(self.t("characters.extract"))
        dialog.configure(background=COLORS["surface"])
        dialog.transient(self.winfo_toplevel())
        dialog.resizable(True, True)
        ttk.Label(
            dialog,
            text=self.t("characters.chooseArticles"),
            style="CardLabel.TLabel",
            wraplength=420,
        ).pack(anchor="w", padx=16, pady=(16, 6))
        controls = tk.Frame(dialog, background=COLORS["surface"])
        controls.pack(fill="x", padx=16, pady=(0, 6))
        hint = ttk.Label(controls, text="", style="CardMuted.TLabel", wraplength=420)
        buttons = tk.Frame(dialog, background=COLORS["surface"])
        buttons.pack(side="bottom", fill="x", padx=16, pady=12)
        ttk.Button(buttons, text=self.t("common.cancel"), command=dialog.destroy).pack(side="right")
        list_frame = tk.Frame(dialog, background=COLORS["surface"])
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
        tree.column("#0", width=330)
        for article in articles:
            tree.insert("", "end", str(article["id"]), text=article["title"])
        rows = tree.get_children()
        list_frame.pack(fill="both", expand=True, padx=16, pady=(0, 4))

        def update_hint(_event: tk.Event | None = None) -> None:
            hint.configure(
                text=self.t("characters.selectHint").format(
                    selected=len(tree.selection()), total=len(rows)
                )
            )

        def select_all() -> None:
            if rows:
                tree.selection_set(*rows)

        def clear_all() -> None:
            tree.selection_remove(*tree.selection())

        hint.pack(anchor="w")
        ttk.Button(controls, text=self.t("characters.selectAll"), command=select_all).pack(
            side="left"
        )
        ttk.Button(controls, text=self.t("characters.clearSelection"), command=clear_all).pack(
            side="left", padx=(8, 0)
        )
        tree.bind("<<TreeviewSelect>>", update_hint)
        update_hint()

        drag: dict[str, str] = {"anchor": ""}

        def press(event: tk.Event) -> None:
            drag["anchor"] = tree.identify_row(event.y)

        def motion(event: tk.Event) -> str | None:
            anchor = drag["anchor"]
            if not anchor or not rows:
                return None
            view_height = tree.winfo_height()
            y = event.y
            if y < 1:
                tree.yview_scroll(-1, "units")
                y = 1
            elif y >= view_height:
                tree.yview_scroll(1, "units")
                y = view_height - 1
            row = tree.identify_row(y)
            if not row:
                return None
            start, end = rows.index(anchor), rows.index(row)
            if start > end:
                start, end = end, start
            tree.selection_set(*rows[start : end + 1])
            return "break"

        def release(_event: tk.Event) -> None:
            drag["anchor"] = ""

        def select_all_key(_event: tk.Event) -> str:
            select_all()
            return "break"

        tree.bind("<ButtonPress-1>", press)
        tree.bind("<B1-Motion>", motion)
        tree.bind("<ButtonRelease-1>", release)
        dialog.bind("<Control-a>", select_all_key)
        dialog.bind("<Control-A>", select_all_key)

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
        dialog.update_idletasks()
        width = max(460, dialog.winfo_reqwidth())
        height = dialog.winfo_reqheight()
        screen_height = dialog.winfo_screenheight()
        height = min(height, max(300, screen_height - 120))
        parent = self.winfo_toplevel()
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - width) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - height) // 3)
        dialog.geometry(f"{width}x{height}+{x}+{y}")
        dialog.minsize(420, 280)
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

        self.run_background(
            work, done, failed=lambda _exc: self.extract_button.state(["!disabled"])
        )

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
