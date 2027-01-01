"""Native relationship-network workspace: visual map, list, and AI helpers."""

from __future__ import annotations

import contextlib
import math
import random
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any

from .widgets import COLORS, FONT_FAMILY, Card, Page, section_title

LABEL_LIMIT = 60
DETAIL_LIMIT = 500
EDGE_LABEL_LIMIT = 12
NODE_RADIUS = 20
SELECTED_RADIUS = 24
NODE_HIT_RADIUS = 30
LAYOUT_SEED = 20261231
ELLIPSIS = "\u2026"
MERGE_JOINER = "\u3001"


def _boxes_overlap(
    first: tuple[float, float, float, float], second: tuple[float, float, float, float]
) -> bool:
    return not (
        first[2] <= second[0]
        or first[0] >= second[2]
        or first[3] <= second[1]
        or first[1] >= second[3]
    )


class RelationsPage(Page):
    def _build(self) -> None:
        self.nodes: list[dict[str, Any]] = []
        self.edges: list[dict[str, Any]] = []
        self.node_positions: dict[int, tuple[float, float]] = {}
        self.node_items: dict[int, int] = {}
        self.edge_items: dict[int, int] = {}
        self.relation_rows: dict[str, dict[str, Any]] = {}
        self.selected_node: int | None = None
        self.selected_edge_id: int | None = None
        self._normalized_positions: dict[int, tuple[float, float]] = {}
        self._redraw_job: str | None = None
        self._layout_key: tuple[Any, ...] | None = None
        self._layout_cache: dict[int, tuple[float, float]] = {}
        self._network_key: tuple[Any, ...] | None = None
        self._drawn_size: tuple[int, int] | None = None

        self.heading(self.t("nav.relations"), self.t("relations.subtitle"))
        self._build_toolbar()
        self._build_panes()
        self.refresh()

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------
    def _build_toolbar(self) -> None:
        toolbar = tk.Frame(self, background=COLORS["background"])
        toolbar.pack(fill="x", pady=(0, 10))

        first = tk.Frame(toolbar, background=COLORS["background"])
        first.pack(fill="x")
        self.extract_button = ttk.Button(
            first,
            text=self.t("relations.extract"),
            style="Accent.TButton",
            command=self.extract_relations,
        )
        self.extract_button.pack(side="left")
        self.organize_button = ttk.Button(
            first,
            text=self.t("relations.organize"),
            command=self.organize_characters,
        )
        self.organize_button.pack(side="left", padx=(8, 0))
        self.use_web = tk.BooleanVar(value=True)
        self.web_check = ttk.Checkbutton(
            first, text=self.t("relations.useWeb"), variable=self.use_web
        )
        self.web_check.pack(side="left", padx=(12, 0))

        second = tk.Frame(toolbar, background=COLORS["background"])
        second.pack(fill="x", pady=(6, 0))
        self.add_button = ttk.Button(
            second, text=self.t("relations.add"), command=self.add_relationship
        )
        self.add_button.pack(side="left")
        self.delete_button = ttk.Button(
            second,
            text=self.t("relations.delete"),
            style="Danger.TButton",
            command=self.delete_relationship,
        )
        self.delete_button.pack(side="left", padx=(8, 0))
        self.refresh_button = ttk.Button(
            second, text=self.t("common.refresh"), command=self.refresh
        )
        self.refresh_button.pack(side="left", padx=(8, 0))

    def _build_panes(self) -> None:
        panes = ttk.Panedwindow(self, orient="horizontal")
        panes.pack(fill="both", expand=True)

        left_card = Card(panes, padding=12)
        right_card = Card(panes, padding=12)
        panes.add(left_card, weight=5)
        panes.add(right_card, weight=3)
        left = left_card.body
        right = right_card.body

        section_title(left, self.t("nav.relations")).pack(anchor="w", pady=(0, 8))
        self.canvas = tk.Canvas(
            left,
            width=420,
            height=360,
            background=COLORS["surface"],
            highlightthickness=1,
            highlightbackground=COLORS["line"],
            bd=0,
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<Button-1>", self._on_canvas_click)
        self.canvas.bind("<Double-Button-1>", self._on_canvas_double_click)

        list_header = tk.Frame(right, background=COLORS["surface"])
        list_header.pack(fill="x")
        section_title(list_header, self.t("relations.list")).pack(side="left")
        self.relation_count = ttk.Label(list_header, text="", style="CardMuted.TLabel")
        self.relation_count.pack(side="right")
        table = tk.Frame(right, background=COLORS["surface"])
        table.pack(fill="both", expand=True, pady=(10, 6))
        scrollbar = ttk.Scrollbar(table, orient="vertical")
        self.relation_tree = ttk.Treeview(
            table,
            columns=("source", "label", "target"),
            show="headings",
            selectmode="browse",
            yscrollcommand=scrollbar.set,
        )
        scrollbar.configure(command=self.relation_tree.yview)
        scrollbar.pack(side="right", fill="y")
        self.relation_tree.pack(side="left", fill="both", expand=True)
        self.relation_tree.heading("source", text=self.t("relations.source"))
        self.relation_tree.heading("label", text=self.t("relations.label"))
        self.relation_tree.heading("target", text=self.t("relations.target"))
        self.relation_tree.column("source", width=86, anchor="w")
        self.relation_tree.column("label", width=112, anchor="w")
        self.relation_tree.column("target", width=86, anchor="w")
        self.relation_tree.bind("<<TreeviewSelect>>", self._on_relation_select)

        self.detail_label = ttk.Label(
            right, text="", style="CardMuted.TLabel", wraplength=250, justify="left"
        )
        self.detail_label.pack(anchor="w", fill="x", pady=(4, 8))
        ttk.Label(
            right,
            text=self.t("relations.hint"),
            style="CardMuted.TLabel",
            wraplength=250,
            justify="left",
        ).pack(anchor="w")

    # ------------------------------------------------------------------
    # Data flow
    # ------------------------------------------------------------------
    def on_show(self) -> None:
        data = self.runtime.characters_network()
        nodes = list(data.get("nodes") or [])
        edges = list(data.get("edges") or [])
        if (
            self._network_key is not None
            and self._network_key == self._network_signature(nodes, edges)
            and self._drawn_size is not None
            and self._drawn_size == self._canvas_size()
        ):
            return
        self._apply_network(data)

    def close(self) -> None:
        self._cancel_scheduled_redraw()
        super().close()

    def refresh(self) -> None:
        self._apply_network(self.runtime.characters_network())

    @staticmethod
    def _network_signature(
        nodes: list[dict[str, Any]], edges: list[dict[str, Any]]
    ) -> tuple[Any, ...]:
        """Fields that affect what the page renders; used to skip unchanged refreshes."""
        node_key = tuple(
            (
                int(node["id"]),
                str(node.get("name") or ""),
                str(node.get("role") or ""),
            )
            for node in nodes
        )
        edge_key = tuple(
            (
                int(edge["id"]),
                int(edge["source_id"]),
                int(edge["target_id"]),
                str(edge.get("label") or ""),
                str(edge.get("detail") or ""),
                str(edge.get("source_name") or ""),
                str(edge.get("target_name") or ""),
            )
            for edge in edges
        )
        return node_key, edge_key

    def _apply_network(self, data: dict[str, Any]) -> None:
        self.nodes = list(data.get("nodes") or [])
        self.edges = list(data.get("edges") or [])
        self._network_key = self._network_signature(self.nodes, self.edges)
        known = {int(node["id"]) for node in self.nodes}
        if self.selected_node not in known:
            self.selected_node = None
        if self.selected_edge_id is not None and not any(
            int(edge["id"]) == self.selected_edge_id for edge in self.edges
        ):
            self.selected_edge_id = None
        self._normalized_positions = self._layout_normalized()
        self._sync_relations()
        self._redraw_now()

    def _sync_relations(self) -> None:
        selected = self.relation_tree.selection()
        keep = selected[0] if selected else ""
        self.relation_tree.delete(*self.relation_tree.get_children())
        self.relation_rows = {}
        for edge in self.edges:
            node = str(edge["id"])
            self.relation_rows[node] = edge
            self.relation_tree.insert(
                "",
                "end",
                node,
                values=(
                    str(edge.get("source_name") or ""),
                    str(edge.get("label") or ""),
                    str(edge.get("target_name") or ""),
                ),
            )
        if keep and self.relation_tree.exists(keep):
            self.relation_tree.selection_set(keep)
            self.relation_tree.see(keep)
        self.relation_count.configure(text=self.t("relations.count").format(count=len(self.edges)))
        self._show_detail()

    def _on_relation_select(self, _event: tk.Event | None = None) -> None:
        selection = self.relation_tree.selection()
        if selection:
            with contextlib.suppress(ValueError):
                self.selected_edge_id = int(selection[0])
        else:
            self.selected_edge_id = None
        self._show_detail()
        self._schedule_redraw()

    def _show_detail(self) -> None:
        selection = self.relation_tree.selection()
        edge = self.relation_rows.get(selection[0]) if selection else None
        if edge is None:
            self.detail_label.configure(text="")
            return
        source = str(edge.get("source_name") or "")
        label = str(edge.get("label") or "")
        target = str(edge.get("target_name") or "")
        line = f"{source} - {label} - {target}"
        detail = str(edge.get("detail") or "").strip()
        self.detail_label.configure(text=f"{line}\n{detail}" if detail else line)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def extract_relations(self) -> None:
        if self.runtime.characters.count() < 2:
            messagebox.showinfo(
                self.t("relations.extract"), self.t("relations.noCharacters"), parent=self
            )
            return
        self.extract_button.state(["disabled"])

        def work() -> dict[str, Any]:
            return self.runtime.extract_relations()

        def done(result: dict[str, Any]) -> None:
            self.extract_button.state(["!disabled"])
            self.refresh()
            items = result.get("items") or []
            added = int(result.get("added") or 0)
            if not items:
                self.app.set_status(self.t("relations.extractNone"))
                messagebox.showinfo(
                    self.t("relations.extract"), self.t("relations.extractNone"), parent=self
                )
                return
            message = self.t("relations.extractDone").format(count=len(items), added=added)
            self.app.set_status(message)
            messagebox.showinfo(self.t("relations.extract"), message, parent=self)

        self.run_background(
            work, done, failed=lambda _exc: self.extract_button.state(["!disabled"])
        )

    def organize_characters(self) -> None:
        self.organize_button.state(["disabled"])
        use_web = bool(self.use_web.get())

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
                self.t("relations.organizeTitle"), self.t("relations.organizeNone"), parent=self
            )
            return 0
        details = "\n".join(
            self.t("relations.organizeDetail").format(
                keep=str(group.get("keep_name") or ""),
                merge=MERGE_JOINER.join(str(name) for name in (group.get("merge_names") or [])),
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
        self.refresh()
        self._notify_pages()
        self.app.set_status(
            self.t("relations.organizeMerged").format(groups=merged_groups, removed=removed)
        )
        return removed

    def add_relationship(self) -> None:
        characters = self.runtime.characters.list()
        if len(characters) < 2:
            messagebox.showinfo(
                self.t("relations.addTitle"), self.t("relations.noCharacters"), parent=self
            )
            return
        dialog = tk.Toplevel(self)
        dialog.title(self.t("relations.addTitle"))
        dialog.configure(background=COLORS["surface"])
        dialog.transient(self.winfo_toplevel())
        dialog.resizable(True, True)

        buttons = tk.Frame(dialog, background=COLORS["surface"])
        buttons.pack(side="bottom", fill="x", padx=16, pady=12)
        form = tk.Frame(dialog, background=COLORS["surface"])
        form.pack(fill="both", expand=True, padx=16, pady=(16, 6))
        form.columnconfigure(1, weight=1)

        names = [str(character.get("name") or "") for character in characters]
        rows = (
            ("relations.source", "combobox", 0),
            ("relations.target", "combobox", 1),
            ("relations.label", "entry", 2),
            ("relations.detail", "entry", 3),
        )
        controls: list[Any] = []
        for key, kind, row in rows:
            ttk.Label(form, text=self.t(key), style="CardLabel.TLabel").grid(
                row=row, column=0, sticky="w", padx=(0, 10), pady=6
            )
            if kind == "combobox":
                widget: Any = ttk.Combobox(form, state="readonly", values=names)
            else:
                widget = ttk.Entry(form)
            widget.grid(row=row, column=1, sticky="ew", pady=6)
            controls.append(widget)
        source, target, label_entry, detail_entry = controls
        source.current(0)
        target.current(1)

        def limit_entry(entry: ttk.Entry, maximum: int) -> None:
            check = dialog.register(lambda proposed: len(proposed) <= maximum)
            entry.configure(validate="key", validatecommand=(check, "%P"))

        limit_entry(label_entry, LABEL_LIMIT)
        limit_entry(detail_entry, DETAIL_LIMIT)

        def submit() -> None:
            source_index = source.current()
            target_index = target.current()
            if source_index < 0 or target_index < 0:
                messagebox.showwarning(
                    self.t("relations.addTitle"),
                    self.t("relations.pickCharacters"),
                    parent=dialog,
                )
                return
            source_id = int(characters[source_index]["id"])
            target_id = int(characters[target_index]["id"])
            if source_id == target_id:
                messagebox.showwarning(
                    self.t("relations.addTitle"),
                    self.t("relations.pickCharacters"),
                    parent=dialog,
                )
                return
            label_value = label_entry.get().strip()
            if not label_value:
                messagebox.showwarning(
                    self.t("relations.addTitle"),
                    self.t("relations.labelRequired"),
                    parent=dialog,
                )
                return
            try:
                self.runtime.create_character_relation(
                    {
                        "source_id": source_id,
                        "target_id": target_id,
                        "label": label_value,
                        "detail": detail_entry.get().strip(),
                    }
                )
            except ValueError as exc:
                self.app.show_error(str(exc))
                return
            dialog.destroy()
            self.refresh()
            self.app.set_status(self.t("relations.added"))

        ttk.Button(buttons, text=self.t("common.cancel"), command=dialog.destroy).pack(side="right")
        ttk.Button(
            buttons,
            text=self.t("relations.confirm"),
            style="Accent.TButton",
            command=submit,
        ).pack(side="right", padx=(0, 8))

        dialog.update_idletasks()
        width = max(480, dialog.winfo_reqwidth())
        height = min(dialog.winfo_reqheight(), max(240, dialog.winfo_screenheight() - 160))
        parent = self.winfo_toplevel()
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - width) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - height) // 3)
        dialog.geometry(f"{width}x{height}+{x}+{y}")
        dialog.minsize(420, 240)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.grab_set()
        dialog.wait_window()

    def delete_relationship(self) -> None:
        selection = self.relation_tree.selection()
        if not selection:
            self.app.set_status(self.t("relations.select"))
            return
        try:
            relation_id = int(selection[0])
        except ValueError:
            return
        if not messagebox.askyesno(
            self.t("relations.delete"), self.t("relations.confirmDelete"), parent=self
        ):
            return
        self.runtime.delete_character_relation(relation_id)
        self.refresh()
        self.app.set_status(self.t("relations.deleted"))

    def _notify_pages(self) -> None:
        characters = self.app.pages["characters"]
        characters.refresh_list()
        reload_current = getattr(characters, "reload_current", None)
        if callable(reload_current):
            reload_current()
        writing = self.app.pages.get("writing")
        if writing is not None:
            writing.refresh_characters()

    # ------------------------------------------------------------------
    # Graph layout and drawing
    # ------------------------------------------------------------------
    def _layout_normalized(self) -> dict[int, tuple[float, float]]:
        ids = [int(node["id"]) for node in self.nodes]
        known = set(ids)
        pairs: list[tuple[int, int]] = []
        for edge in self.edges:
            source = int(edge["source_id"])
            target = int(edge["target_id"])
            if source in known and target in known and source != target:
                pairs.append((source, target))
        key = (tuple(ids), tuple(pairs))
        if key == self._layout_key:
            return dict(self._layout_cache)
        result = self._compute_layout(ids, pairs)
        self._layout_key = key
        self._layout_cache = result
        return dict(result)

    def _compute_layout(
        self, ids: list[int], pairs: list[tuple[int, int]]
    ) -> dict[int, tuple[float, float]]:
        count = len(ids)
        if count == 0:
            return {}
        if count == 1:
            return {ids[0]: (0.5, 0.5)}
        if not pairs:
            return {
                character_id: (
                    0.5 + 0.36 * math.cos(2 * math.pi * index / count),
                    0.5 + 0.36 * math.sin(2 * math.pi * index / count),
                )
                for index, character_id in enumerate(ids)
            }
        rng = random.Random(LAYOUT_SEED)
        positions = {
            character_id: [
                0.5 + 0.34 * math.cos(2 * math.pi * index / count) + rng.uniform(-0.02, 0.02),
                0.5 + 0.34 * math.sin(2 * math.pi * index / count) + rng.uniform(-0.02, 0.02),
            ]
            for index, character_id in enumerate(ids)
        }
        area = 0.9 * 0.9
        k = math.sqrt(area / count) * 1.25
        temperature = 0.16
        iterations = 90 if count <= 80 else 40
        for _ in range(iterations):
            displacement = {character_id: [0.0, 0.0] for character_id in ids}
            for first_index in range(count):
                first = ids[first_index]
                for second_index in range(first_index + 1, count):
                    second = ids[second_index]
                    dx = positions[first][0] - positions[second][0]
                    dy = positions[first][1] - positions[second][1]
                    distance = math.hypot(dx, dy) or 0.001
                    force = k * k / distance
                    ux, uy = dx / distance, dy / distance
                    displacement[first][0] += ux * force
                    displacement[first][1] += uy * force
                    displacement[second][0] -= ux * force
                    displacement[second][1] -= uy * force
            for source, target in pairs:
                dx = positions[source][0] - positions[target][0]
                dy = positions[source][1] - positions[target][1]
                distance = math.hypot(dx, dy) or 0.001
                force = distance * distance / k
                ux, uy = dx / distance, dy / distance
                displacement[source][0] -= ux * force
                displacement[source][1] -= uy * force
                displacement[target][0] += ux * force
                displacement[target][1] += uy * force
            for character_id in ids:
                dx, dy = displacement[character_id]
                length = math.hypot(dx, dy) or 0.001
                step = min(length, temperature)
                positions[character_id][0] += dx / length * step
                positions[character_id][1] += dy / length * step
                positions[character_id][0] = min(0.95, max(0.05, positions[character_id][0]))
                positions[character_id][1] = min(0.95, max(0.05, positions[character_id][1]))
            temperature *= 0.95
        xs = [positions[character_id][0] for character_id in ids]
        ys = [positions[character_id][1] for character_id in ids]
        span_x = max(xs) - min(xs)
        span_y = max(ys) - min(ys)
        result: dict[int, tuple[float, float]] = {}
        for character_id in ids:
            nx = (
                0.05 + 0.9 * (positions[character_id][0] - min(xs)) / span_x
                if (span_x > 1e-6)
                else 0.5
            )
            ny = (
                0.05 + 0.9 * (positions[character_id][1] - min(ys)) / span_y
                if (span_y > 1e-6)
                else 0.5
            )
            result[character_id] = (nx, ny)
        return result

    def _canvas_size(self) -> tuple[int, int] | None:
        try:
            return int(self.canvas.winfo_width()), int(self.canvas.winfo_height())
        except tk.TclError:
            return None

    def _cancel_scheduled_redraw(self) -> None:
        if self._redraw_job is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(self._redraw_job)
            self._redraw_job = None

    def _schedule_redraw(self, delay_ms: int = 30) -> None:
        if self._closed:
            return
        if self._redraw_job is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(self._redraw_job)
        self._redraw_job = self.after(delay_ms, self._scheduled_redraw)

    def _redraw_now(self) -> None:
        self._cancel_scheduled_redraw()
        self._redraw()

    def _on_canvas_configure(self, _event: tk.Event | None = None) -> None:
        if self._closed:
            return
        if _event is not None:
            size = (int(_event.width), int(_event.height))
            if size == self._drawn_size or size[0] < 80 or size[1] < 80:
                return
        self._schedule_redraw(30)

    def _scheduled_redraw(self) -> None:
        self._redraw_job = None
        if not self._closed:
            self._redraw()

    def _redraw(self) -> None:
        if self._closed:
            return
        try:
            width = int(self.canvas.winfo_width())
            height = int(self.canvas.winfo_height())
        except tk.TclError:
            return
        if width < 80 or height < 80:
            self._drawn_size = None
            self.node_positions = {}
            if not self.nodes:
                self._draw_empty(max(width, 400), max(height, 300))
            return
        canvas = self.canvas
        canvas.delete("all")
        self._drawn_size = (width, height)
        self.node_items = {}
        self.edge_items = {}
        if not self.nodes:
            self.node_positions = {}
            self._draw_empty(width, height)
            return
        normalized = self._normalized_positions or self._layout_normalized()
        pad_x = min(54.0, width / 7)
        pad_y = min(44.0, height / 8)
        usable_height = max(40.0, height - pad_y - 58)
        positions = {
            character_id: (
                pad_x + nx * (width - 2 * pad_x),
                pad_y + ny * usable_height,
            )
            for character_id, (nx, ny) in normalized.items()
        }
        self.node_positions = positions
        # Reserve each node and its caption so edge labels never cover them.
        occupied: list[tuple[float, float, float, float]] = [
            (
                point[0] - SELECTED_RADIUS - 8,
                point[1] - SELECTED_RADIUS - 8,
                point[0] + SELECTED_RADIUS + 8,
                point[1] + SELECTED_RADIUS + 34,
            )
            for point in positions.values()
        ]
        for grid_x in range(20, int(width), 32):
            for grid_y in range(20, int(height), 32):
                canvas.create_oval(
                    grid_x - 1,
                    grid_y - 1,
                    grid_x + 1,
                    grid_y + 1,
                    fill=COLORS["surface_soft"],
                    outline="",
                    tags=("grid",),
                )
        for index, edge in enumerate(self.edges):
            source = positions.get(int(edge["source_id"]))
            target = positions.get(int(edge["target_id"]))
            if source is None or target is None:
                continue
            selected_edge = int(edge["id"]) == self.selected_edge_id
            line = canvas.create_line(
                source[0],
                source[1],
                target[0],
                target[1],
                fill=COLORS["accent"] if selected_edge else "#aab1cf",
                width=3 if selected_edge else 2,
                capstyle="round",
                tags=("edge",),
            )
            self.edge_items[int(edge["id"])] = line
            dx = target[0] - source[0]
            dy = target[1] - source[1]
            length = math.hypot(dx, dy) or 1.0
            ux, uy = dx / length, dy / length
            target_id = int(edge["target_id"])
            target_radius = SELECTED_RADIUS if target_id == self.selected_node else NODE_RADIUS
            tip_x = target[0] - ux * (target_radius + 4)
            tip_y = target[1] - uy * (target_radius + 4)
            base_x = tip_x - ux * 9
            base_y = tip_y - uy * 9
            canvas.create_polygon(
                tip_x,
                tip_y,
                base_x - uy * 4.5,
                base_y + ux * 4.5,
                base_x + uy * 4.5,
                base_y - ux * 4.5,
                fill=COLORS["accent"] if selected_edge else "#aab1cf",
                outline="",
                tags=("edge-arrow",),
            )
            label = str(edge.get("label") or "").strip()
            if not label:
                continue
            if len(label) > EDGE_LABEL_LIMIT:
                label = label[:EDGE_LABEL_LIMIT] + ELLIPSIS
            side = 1 if index % 2 == 0 else -1
            mid_x = (source[0] + target[0]) / 2 - dy / length * 12 * side
            mid_y = (source[1] + target[1]) / 2 + dx / length * 12 * side
            text_item = canvas.create_text(
                mid_x,
                mid_y,
                text=label,
                fill=COLORS["muted"],
                font=(FONT_FAMILY, 9),
                tags=("edge-label",),
            )
            box = canvas.bbox(text_item)
            if not box:
                continue
            padded = (box[0] - 2, box[1] - 1, box[2] + 2, box[3] + 1)
            if not selected_edge and any(_boxes_overlap(padded, other) for other in occupied):
                # Dense graphs: drop labels that would collide with a node or another label.
                canvas.delete(text_item)
                continue
            backdrop = canvas.create_rectangle(
                *padded,
                fill=COLORS["surface"],
                outline="",
                tags=("edge-label-bg",),
            )
            canvas.tag_lower(backdrop, text_item)
            occupied.append(padded)
        for node in self.nodes:
            character_id = int(node["id"])
            point = positions.get(character_id)
            if point is None:
                continue
            selected = character_id == self.selected_node
            radius = SELECTED_RADIUS if selected else NODE_RADIUS
            canvas.create_oval(
                point[0] - radius + 2,
                point[1] - radius + 3,
                point[0] + radius + 2,
                point[1] + radius + 3,
                fill="#e4e7f3",
                outline="",
                tags=("node-shadow",),
            )
            oval = canvas.create_oval(
                point[0] - radius,
                point[1] - radius,
                point[0] + radius,
                point[1] + radius,
                fill=COLORS["accent"] if selected else COLORS["accent_soft"],
                outline=COLORS["accent_pressed"] if selected else "#7f82e2",
                width=3 if selected else 2,
                tags=("node",),
            )
            self.node_items[character_id] = oval
            name = str(node.get("name") or "")
            short = name.strip()
            monogram = short[:2] if len(short) >= 2 and not short.isascii() else short[:1].upper()
            canvas.create_text(
                point[0],
                point[1],
                text=monogram or "?",
                fill="#ffffff" if selected else COLORS["accent_ink"],
                font=(FONT_FAMILY, 9, "bold"),
                tags=("node-initial",),
            )
            canvas.create_text(
                point[0],
                point[1] + radius + 13,
                text=name,
                fill=COLORS["accent_ink"] if selected else COLORS["ink"],
                font=(FONT_FAMILY, 9, "bold" if selected else "normal"),
                tags=("node-label",),
            )

    def _draw_empty(self, width: float, height: float) -> None:
        self.canvas.delete("all")
        self.node_items = {}
        self.edge_items = {}
        self.canvas.create_text(
            width / 2,
            height / 2,
            text=self.t("relations.empty"),
            fill=COLORS["muted"],
            font=(FONT_FAMILY, 11),
            width=max(180, int(width) - 80),
            justify="center",
        )

    # ------------------------------------------------------------------
    # Canvas interaction
    # ------------------------------------------------------------------
    def _node_at(self, x: float, y: float) -> int | None:
        best: int | None = None
        best_distance = float(NODE_HIT_RADIUS)
        for character_id, (cx, cy) in self.node_positions.items():
            distance = math.hypot(x - cx, y - cy)
            if distance <= best_distance:
                best = character_id
                best_distance = distance
        return best

    def _select_node(self, character_id: int) -> None:
        node = next(
            (item for item in self.nodes if int(item["id"]) == character_id),
            None,
        )
        if node is None:
            return
        self.selected_node = character_id
        self.app.set_status(self.t("relations.selected").format(name=str(node.get("name") or "")))
        self._redraw_now()

    def _open_character(self, character_id: int) -> None:
        characters = self.app.pages["characters"]
        self.app.show_page("characters")
        characters.refresh_list(character_id)

    def _on_canvas_click(self, event: tk.Event) -> None:
        character_id = self._node_at(event.x, event.y)
        if character_id is not None:
            self._select_node(character_id)

    def _on_canvas_double_click(self, event: tk.Event) -> None:
        character_id = self._node_at(event.x, event.y)
        if character_id is None:
            return
        self._select_node(character_id)
        self._open_character(character_id)
