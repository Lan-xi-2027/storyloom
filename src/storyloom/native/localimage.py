"""Native page for the local image deployment assistant (hardware -> model -> ComfyUI)."""

from __future__ import annotations

import contextlib
import inspect
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Any

from PIL import Image, ImageTk

from .widgets import COLORS, FONT_FAMILY, Card, Page, ScrollableFrame, section_title

STEP_IDS: tuple[str, ...] = ("config", "server", "workflow", "model", "test")
REQUIRED_STEPS: tuple[str, ...] = ("config", "server", "workflow", "model")
ACTIVE_STATES = frozenset({"queued", "running"})
PROVIDER_NAMES = {"comfyui": "ComfyUI", "a1111": "A1111", "openai": "OpenAI"}


def format_bytes(value: Any) -> str:
    """Human-readable size using decimal units, matching the catalog and docs."""
    try:
        size = float(value)
    except (TypeError, ValueError):
        return "—"
    if size <= 0:
        return "0 B"
    units = ("B", "KB", "MB", "GB", "TB")
    index = 0
    while size >= 1000 and index < len(units) - 1:
        size /= 1000
        index += 1
    if index == 0:
        return f"{int(size)} B"
    return f"{size:.1f} {units[index]}"


def format_gb(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "0"
    if abs(number - round(number)) < 0.05:
        return f"{number:.0f}"
    return f"{number:.1f}"


def _number(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class LocalImagePage(Page):
    """Guide the user from hardware detection to a working local ComfyUI backend."""

    POLL_MS = 400
    PREVIEW_SIZE = 120

    def _build(self) -> None:
        self.configure(padding=(26, 14))
        self.report: dict[str, Any] | None = None
        self.models: dict[str, dict[str, Any]] = {}
        self.model_order: list[str] = []
        self.selected: str | None = None
        self._primary_id: str | None = None
        self._target_root: Path | None = None
        self._scanning = False
        self._step_state: dict[str, dict[str, Any]] = {
            step: {"id": step, "ok": None, "detail": ""} for step in STEP_IDS
        }
        self._preview_result: dict[str, Any] | None = None
        self.preview_image: Any = None
        self._download_tasks: list[dict[str, Any]] = []
        self._download_states: dict[str, str] = {}
        self._active_download: str | None = None
        self._download_error = ""
        self._poll_job: str | None = None
        self._build_header()
        self.scroll = ScrollableFrame(self)
        self.scroll.pack(fill="both", expand=True)
        content = self.scroll.inner
        self._build_hardware_row(content)
        self._build_recommend_card(content)
        self.bind("<Destroy>", self._on_destroy, add="+")
        self._render_steps()
        self.refresh_backend()

    # -- construction ---------------------------------------------------------
    def _build_header(self) -> None:
        header = tk.Frame(self, background=COLORS["background"])
        header.pack(fill="x", pady=(0, 10))
        left = tk.Frame(header, background=COLORS["background"])
        left.pack(side="left", fill="x", expand=True)
        tk.Frame(left, background=COLORS["accent"], width=30, height=3).pack(anchor="w")
        ttk.Label(left, text=self.t("nav.localgen"), style="Title.TLabel").pack(
            anchor="w", pady=(7, 0)
        )
        ttk.Label(left, text=self.t("localgen.subtitle"), style="Subtitle.TLabel").pack(
            anchor="w", pady=(2, 0)
        )
        self.refresh_button = ttk.Button(
            header, text=self.t("localgen.refresh"), command=self.refresh
        )
        self.refresh_button.pack(side="right", anchor="n", pady=(6, 0))
        if self.runtime.config.app.demo_mode:
            notice = tk.Frame(
                self,
                background=COLORS["gold_soft"],
                highlightthickness=1,
                highlightbackground="#f3d9c4",
            )
            notice.pack(fill="x", pady=(0, 10))
            tk.Label(
                notice,
                text=self.t("localgen.demoNotice"),
                background=COLORS["gold_soft"],
                foreground=COLORS["warning"],
                font=(FONT_FAMILY, 9),
                anchor="w",
                padx=12,
                pady=4,
            ).pack(fill="x")
            self.demo_notice = notice

    def _build_hardware_row(self, parent: tk.Frame) -> None:
        row = tk.Frame(parent, background=COLORS["background"])
        row.pack(fill="x", pady=(0, 10))
        self._hardware_row = row
        # No uniform group here: both cards must be able to keep their own minimum
        # width, otherwise long English labels force the row past the page width.
        row.columnconfigure(0, weight=2)
        row.columnconfigure(1, weight=3)
        left_card = Card(row, padding=14)
        left_card.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        right_card = Card(row, padding=14)
        right_card.grid(row=0, column=1, sticky="nsew")
        self._build_hardware_card(left_card.body)
        self._build_comfy_card(right_card.body)

    def _build_hardware_card(self, body: tk.Frame) -> None:
        section_title(body, self.t("localgen.localCard")).pack(anchor="w", pady=(0, 8))
        grid = tk.Frame(body, background=COLORS["surface"])
        grid.pack(fill="x")
        grid.columnconfigure(1, weight=1)
        self.hw_values: dict[str, ttk.Label] = {}
        rows = (
            ("gpu", "localgen.hardwareGpu"),
            ("vram", "localgen.hardwareVram"),
            ("ram", "localgen.hardwareRam"),
            ("cpu", "localgen.hardwareCpu"),
            ("disk", "localgen.hardwareDisk"),
        )
        for index, (key, label_key) in enumerate(rows):
            ttk.Label(grid, text=self.t(label_key), style="CardLabel.TLabel").grid(
                row=index, column=0, sticky="w", padx=(0, 12), pady=2
            )
            value = ttk.Label(grid, text="—", style="CardMuted.TLabel", justify="left")
            value.grid(row=index, column=1, sticky="w", pady=2)
            self.hw_values[key] = value
        index = len(rows)
        ttk.Label(grid, text=self.t("localgen.modelsDir"), style="CardLabel.TLabel").grid(
            row=index, column=0, sticky="w", padx=(0, 12), pady=2
        )
        dir_row = tk.Frame(grid, background=COLORS["surface"])
        dir_row.grid(row=index, column=1, sticky="ew", pady=2)
        dir_row.columnconfigure(0, weight=1)
        self.models_dir_label = ttk.Label(
            dir_row, text="—", style="CardMuted.TLabel", justify="left"
        )
        self.models_dir_label.grid(row=0, column=0, sticky="w")
        self.change_dir_button = ttk.Button(
            dir_row,
            text=self.t("localgen.change"),
            style="Ghost.TButton",
            command=self.choose_directory,
        )
        self.change_dir_button.grid(row=0, column=1, sticky="e", padx=(8, 0))
        index += 1
        ttk.Label(grid, text=self.t("localgen.backend"), style="CardLabel.TLabel").grid(
            row=index, column=0, sticky="w", padx=(0, 12), pady=2
        )
        self.backend_label = ttk.Label(grid, text="—", style="CardMuted.TLabel", justify="left")
        self.backend_label.grid(row=index, column=1, sticky="w", pady=2)
        body.bind("<Configure>", self._on_hardware_resize, add="+")

    def _build_comfy_card(self, body: tk.Frame) -> None:
        header = tk.Frame(body, background=COLORS["surface"])
        header.pack(fill="x")
        section_title(header, self.t("localgen.comfyCard")).pack(side="left")
        self.comfy_chip = tk.Label(
            header,
            text=self.t("localgen.chipStopped"),
            background=COLORS["surface_alt"],
            foreground=COLORS["muted"],
            font=(FONT_FAMILY, 9, "bold"),
            padx=10,
            pady=2,
        )
        self.comfy_chip.pack(side="right")
        self.comfy_status = ttk.Label(
            body, text=self.t("localgen.scanning"), style="CardMuted.TLabel", justify="left"
        )
        self.comfy_status.pack(anchor="w", pady=(6, 0))
        self.comfy_install = ttk.Label(body, text="", style="CardMuted.TLabel", justify="left")
        self.comfy_install.pack(anchor="w", pady=(1, 0))
        self.comfy_message = ttk.Label(body, text="", style="CardWarn.TLabel", justify="left")
        actions = tk.Frame(body, background=COLORS["surface"])
        actions.pack(fill="x", pady=(7, 6))
        self.check_button = ttk.Button(
            actions,
            text=self.t("localgen.checkServer"),
            style="Compact.TButton",
            command=self.check_service,
        )
        self.check_button.pack(side="left")
        self.start_button = ttk.Button(
            actions,
            text=self.t("localgen.startComfy"),
            style="Compact.TButton",
            command=self.start_comfyui,
        )
        self.start_button.pack(side="left", padx=(6, 0))
        self.setup_button = ttk.Button(
            actions,
            text=self.t("localgen.setupAndTest"),
            style="Accent.TButton",
            command=self.setup_and_test,
        )
        self.setup_button.pack(side="right")
        body_row = tk.Frame(body, background=COLORS["surface"])
        body_row.pack(fill="x")
        steps = tk.Frame(body_row, background=COLORS["surface"])
        steps.pack(side="left", fill="both", expand=True)
        steps.columnconfigure(0, weight=1, uniform="localgen-step")
        steps.columnconfigure(1, weight=1, uniform="localgen-step")
        self.step_labels: dict[str, tk.Label] = {}
        for position, step_id in enumerate(STEP_IDS):
            label = tk.Label(
                steps,
                text="",
                background=COLORS["surface"],
                foreground=COLORS["subtle"],
                font=(FONT_FAMILY, 9),
                anchor="w",
            )
            label.grid(row=position // 2, column=position % 2, sticky="w", padx=(0, 8), pady=1)
            self.step_labels[step_id] = label
        self.check_detail = ttk.Label(
            steps,
            text=self.t("localgen.checkNotRun"),
            style="CardMuted.TLabel",
            justify="left",
        )
        self.check_detail.grid(
            row=(len(STEP_IDS) + 1) // 2, column=0, columnspan=2, sticky="w", pady=(4, 0)
        )
        preview_column = tk.Frame(body_row, background=COLORS["surface"])
        preview_column.pack(side="right", padx=(10, 0))
        self.preview_box = tk.Frame(
            preview_column,
            background=COLORS["surface_alt"],
            width=self.PREVIEW_SIZE + 12,
            height=self.PREVIEW_SIZE + 12,
            highlightthickness=1,
            highlightbackground=COLORS["line"],
        )
        self.preview_box.pack()
        self.preview_box.pack_propagate(False)
        self.preview = tk.Label(
            self.preview_box,
            text=self.t("localgen.testHint"),
            background=COLORS["surface_alt"],
            foreground=COLORS["subtle"],
            font=(FONT_FAMILY, 8),
            wraplength=self.PREVIEW_SIZE - 8,
            justify="center",
        )
        self.preview.pack(fill="both", expand=True, padx=4, pady=4)
        self.test_button = ttk.Button(
            preview_column,
            text=self.t("localgen.testImage"),
            style="Ghost.TButton",
            command=self.test_image,
        )
        self.test_button.pack(pady=(2, 0))
        self.preview_result = ttk.Label(
            preview_column,
            text="",
            style="CardMuted.TLabel",
            wraplength=self.PREVIEW_SIZE + 30,
            justify="center",
        )
        self.preview_result.pack()
        body.bind("<Configure>", self._on_comfy_resize, add="+")

    def _build_recommend_card(self, parent: tk.Frame) -> None:
        card = Card(parent, padding=14)
        card.pack(fill="x")
        body = card.body
        header = tk.Frame(body, background=COLORS["surface"])
        header.pack(fill="x", pady=(0, 8))
        section_title(header, self.t("localgen.recommendTitle")).pack(side="left")
        ttk.Label(header, text=self.t("localgen.manualHint"), style="CardMuted.TLabel").pack(
            side="right"
        )
        self._build_banner(body)
        columns = tk.Frame(body, background=COLORS["surface"])
        columns.pack(fill="x")
        columns.columnconfigure(0, weight=3, uniform="localgen-models")
        columns.columnconfigure(1, weight=2, uniform="localgen-models")
        self._build_model_list(columns)
        self._build_detail_panel(columns)
        self._build_download_area(body)
        body.bind("<Configure>", self._on_recommend_resize, add="+")

    def _build_banner(self, body: tk.Frame) -> None:
        banner = tk.Frame(
            body,
            background=COLORS["accent_soft"],
            highlightthickness=1,
            highlightbackground="#ddd9ff",
        )
        banner.pack(fill="x", pady=(0, 9))
        inner = tk.Frame(banner, background=COLORS["accent_soft"])
        inner.pack(fill="x", padx=14, pady=8)
        left = tk.Frame(inner, background=COLORS["accent_soft"])
        left.pack(side="left", fill="x", expand=True)
        line = tk.Frame(left, background=COLORS["accent_soft"])
        line.pack(fill="x", anchor="w")
        self._banner_eyebrow = tk.Label(
            line,
            text=self.t("localgen.bannerEyebrow"),
            background=COLORS["accent_soft"],
            foreground=COLORS["accent_ink"],
            font=(FONT_FAMILY, 9, "bold"),
        )
        self._banner_eyebrow.pack(side="left")
        self.banner_name = tk.Label(
            line,
            text="—",
            background=COLORS["accent_soft"],
            foreground=COLORS["ink"],
            font=(FONT_FAMILY, 13, "bold"),
            anchor="w",
            justify="left",
        )
        self.banner_name.pack(side="left", padx=(10, 0))
        self.banner_reason = tk.Label(
            left,
            text="",
            background=COLORS["accent_soft"],
            foreground=COLORS["muted"],
            font=(FONT_FAMILY, 9),
            anchor="w",
            justify="left",
        )
        self.banner_reason.pack(fill="x", anchor="w", pady=(2, 0))
        actions = tk.Frame(inner, background=COLORS["accent_soft"])
        actions.pack(side="right", anchor="e", padx=(10, 0))
        self._banner_actions = actions
        self.banner_open_button = ttk.Button(
            actions,
            text=self.t("localgen.openDownloadPage"),
            style="Ghost.TButton",
            command=self.open_primary_page,
        )
        self.banner_open_button.pack(side="left")
        self.banner_copy_button = ttk.Button(
            actions,
            text=self.t("localgen.copyLink"),
            style="Ghost.TButton",
            command=self.copy_primary_link,
        )
        self.banner_copy_button.pack(side="left", padx=(2, 0))
        self.banner_button = ttk.Button(
            actions,
            text=self.t("localgen.downloadThis"),
            style="Accent.TButton",
            command=self.banner_action,
        )
        self.banner_button.pack(side="left", padx=(6, 0))
        self._banner_left = left

    def _build_model_list(self, parent: tk.Frame) -> None:
        frame = tk.Frame(parent, background=COLORS["surface"])
        frame.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        tree_frame = tk.Frame(frame, background=COLORS["surface"])
        tree_frame.pack(fill="both", expand=True)
        scrollbar = ttk.Scrollbar(tree_frame, orient="vertical", style="Vertical.TScrollbar")
        self.model_tree = ttk.Treeview(
            tree_frame,
            columns=("name", "vram", "size", "status"),
            show="headings",
            selectmode="browse",
            height=3,
            yscrollcommand=scrollbar.set,
        )
        scrollbar.configure(command=self.model_tree.yview)
        scrollbar.pack(side="right", fill="y")
        self.model_tree.pack(side="left", fill="both", expand=True)
        self.model_tree.heading("name", text=self.t("localgen.colName"))
        self.model_tree.heading("vram", text=self.t("localgen.colVram"))
        self.model_tree.heading("size", text=self.t("localgen.colSize"))
        self.model_tree.heading("status", text=self.t("localgen.colStatus"))
        self.model_tree.column("name", width=150, minwidth=110, stretch=True)
        self.model_tree.column("vram", width=68, minwidth=54, stretch=False, anchor="center")
        self.model_tree.column("size", width=82, minwidth=64, stretch=False, anchor="e")
        self.model_tree.column("status", width=108, minwidth=84, stretch=False, anchor="w")
        self.model_tree.bind("<<TreeviewSelect>>", self._on_model_select)

    def _build_detail_panel(self, parent: tk.Frame) -> None:
        self.detail_panel = tk.Frame(parent, background=COLORS["surface"])
        self.detail_panel.grid(row=0, column=1, sticky="nsew")
        self.detail_name = tk.Label(
            self.detail_panel,
            text=self.t("localgen.selectHint"),
            background=COLORS["surface"],
            foreground=COLORS["ink"],
            font=(FONT_FAMILY, 11, "bold"),
            anchor="w",
            justify="left",
        )
        self.detail_name.pack(fill="x", anchor="w")
        self.detail_summary = ttk.Label(
            self.detail_panel,
            text="",
            style="CardMuted.TLabel",
            justify="left",
        )
        self.detail_summary.pack(fill="x", anchor="w", pady=(3, 0))
        self.detail_license = ttk.Label(
            self.detail_panel, text="", style="CardMuted.TLabel", justify="left"
        )
        self.detail_license.pack(fill="x", anchor="w", pady=(2, 0))
        ttk.Label(
            self.detail_panel,
            text=self.t("localgen.manualLink"),
            style="CardLabel.TLabel",
        ).pack(anchor="w", pady=(6, 2))
        self.link_var = tk.StringVar(value="")
        self.detail_link = ttk.Entry(
            self.detail_panel, textvariable=self.link_var, state="readonly"
        )
        self.detail_link.pack(fill="x")
        buttons = tk.Frame(self.detail_panel, background=COLORS["surface"])
        buttons.pack(fill="x", pady=(6, 0))
        self.detail_copy_button = ttk.Button(
            buttons,
            text=self.t("localgen.copyLink"),
            style="Link.TButton",
            command=self.copy_selected_link,
        )
        self.detail_copy_button.pack(side="left")
        self.detail_open_button = ttk.Button(
            buttons,
            text=self.t("localgen.openDownloadPage"),
            style="Link.TButton",
            command=self.open_selected_page,
        )
        self.detail_open_button.pack(side="left", padx=(2, 0))
        self.detail_download_button = ttk.Button(
            buttons,
            text=self.t("localgen.downloadSelected"),
            style="Link.TButton",
            command=self.detail_action,
        )
        self.detail_download_button.pack(side="right")

    def _build_download_area(self, body: tk.Frame) -> None:
        area = tk.Frame(
            body,
            background=COLORS["surface_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["line"],
        )
        area.pack(fill="x", pady=(9, 0))
        self.download_area = area
        inner = tk.Frame(area, background=COLORS["surface_alt"])
        inner.pack(fill="x", padx=12, pady=7)
        header = tk.Frame(inner, background=COLORS["surface_alt"])
        header.pack(fill="x")
        left = tk.Frame(header, background=COLORS["surface_alt"])
        left.pack(side="left", fill="x", expand=True)
        ttk.Label(left, text=self.t("localgen.downloads"), style="DownloadTitle.TLabel").pack(
            side="left"
        )
        self.download_picker = ttk.Combobox(left, state="readonly", width=28)
        self.download_picker.bind("<<ComboboxSelected>>", self._download_picked)
        self.download_label = ttk.Label(
            left, text=self.t("localgen.downloadIdle"), style="DownloadMuted.TLabel"
        )
        self.download_label.pack(side="left", padx=(10, 0))
        self.cancel_button = ttk.Button(
            header,
            text=self.t("localgen.cancelDownload"),
            style="Danger.TButton",
            command=self.cancel_download,
        )
        self.cancel_button.pack(side="right")
        self.cancel_button.state(["disabled"])
        self.download_progress = ttk.Progressbar(
            inner,
            orient="horizontal",
            mode="determinate",
            maximum=100.0,
            value=0.0,
            style="Local.Horizontal.TProgressbar",
        )
        self.download_progress.pack(fill="x", pady=(6, 0))
        self.download_info = ttk.Label(inner, text="", style="DownloadMuted.TLabel", justify="left")
        self.download_info.pack(fill="x", anchor="w", pady=(3, 0))
        self.download_error = ttk.Label(inner, text="", style="CardWarn.TLabel", justify="left")

    # -- responsive wrapping --------------------------------------------------
    def _on_hardware_resize(self, event: tk.Event) -> None:
        # Derive the card's expected width from the whole row instead of the current
        # allocation: wrapping to the live width feeds back into the requested width
        # and can push the row past the page on narrow English layouts.
        row_width = self._hardware_row.winfo_width()
        if row_width <= 1:
            row_width = event.width
        body_width = max(160, int((row_width - 10) * 0.4) - 28)
        wrap = max(140, body_width - 110)
        for label in self.hw_values.values():
            label.configure(wraplength=wrap)
        self.models_dir_label.configure(wraplength=max(90, body_width - 200))
        self.backend_label.configure(wraplength=wrap)

    def _on_comfy_resize(self, event: tk.Event) -> None:
        wrap = max(200, event.width - 8)
        self.comfy_status.configure(wraplength=wrap)
        self.comfy_install.configure(wraplength=wrap)
        self.comfy_message.configure(wraplength=wrap)
        self.check_detail.configure(wraplength=max(180, event.width - self.PREVIEW_SIZE - 40))

    def _on_recommend_resize(self, event: tk.Event) -> None:
        # Keep the action buttons at full width: let the banner name wrap instead.
        actions_width = self._banner_actions.winfo_reqwidth()
        eyebrow_width = self._banner_eyebrow.winfo_reqwidth()
        left_width = max(160, event.width - actions_width - 44)
        self.banner_name.configure(wraplength=max(120, left_width - eyebrow_width - 14))
        self.banner_reason.configure(wraplength=max(160, left_width - 4))
        self.detail_summary.configure(wraplength=max(180, int(event.width * 0.36)))
        self.detail_license.configure(wraplength=max(180, int(event.width * 0.36)))
        self.detail_name.configure(wraplength=max(180, int(event.width * 0.36)))
        self.download_info.configure(wraplength=max(240, event.width - 30))
        self.download_error.configure(wraplength=max(240, event.width - 30))

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is self:
            self._stop_poll()
            self._closed = True

    # -- lifecycle ------------------------------------------------------------
    def on_show(self) -> None:
        if self._closed:
            return
        self._poll_downloads()
        self.refresh()

    def close(self) -> None:
        self._stop_poll()
        super().close()

    def _stop_poll(self) -> None:
        job = self._poll_job
        self._poll_job = None
        if job is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(job)

    def _service(self) -> Any:
        return getattr(self.runtime, "localgen", None)

    # -- detection ------------------------------------------------------------
    def refresh(self) -> None:
        service = self._service()
        if service is None:
            message = self.t("localgen.unavailable")
            self.comfy_status.configure(text=message)
            self.app.set_status(message)
            return
        if self._scanning:
            return
        self._scanning = True
        self.refresh_button.state(["disabled"])
        target = self._target_root

        def work() -> dict[str, Any]:
            try:
                return {"ok": True, "report": self._read_recommendations(service, target)}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}

        def done(outcome: dict[str, Any]) -> None:
            self._scanning = False
            if self._closed:
                return
            self.refresh_button.state(["!disabled"])
            if outcome.get("ok"):
                self._apply_report(outcome["report"])
                self.app.set_status(self.t("localgen.scanDone"))
            else:
                message = self.t("localgen.refreshFailed").format(error=outcome.get("error") or "")
                self.comfy_status.configure(text=message)
                self.app.set_status(message)

        self.run_background(work, done, busy=False)

    @staticmethod
    def _read_recommendations(service: Any, target: Path | None) -> dict[str, Any]:
        if target is not None:
            method = service.recommendations
            try:
                parameters = inspect.signature(method).parameters
            except (TypeError, ValueError):
                parameters = {}
            if "models_root" in parameters:
                return method(models_root=target)
        return service.recommendations()

    def _apply_report(self, report: dict[str, Any]) -> None:
        report = report if isinstance(report, dict) else {}
        self.report = report
        hardware = report.get("hardware") or {}
        installs = report.get("installs") or []
        running = report.get("running") or {}
        configured = report.get("configured") or {}
        models = report.get("models") or []
        primary = report.get("primary")
        active_install = report.get("active_install") or (installs[0] if installs else None)

        gpu = str(hardware.get("gpu_name") or "").strip()
        vram_gb = _number(hardware.get("vram_gb"))
        has_gpu = bool(hardware.get("has_gpu")) or vram_gb > 0
        self.hw_values["gpu"].configure(
            text=gpu if (has_gpu and gpu) else self.t("localgen.gpuNone")
        )
        self.hw_values["vram"].configure(text=f"{vram_gb:.1f} GB" if vram_gb > 0 else "—")
        ram_gb = _number(hardware.get("ram_gb"))
        self.hw_values["ram"].configure(text=f"{ram_gb:.1f} GB" if ram_gb > 0 else "—")
        cpu = str(hardware.get("cpu") or "").strip()
        threads = hardware.get("cpu_threads")
        if cpu and threads:
            cpu_text = self.t("localgen.cpuValue").format(cpu=cpu, threads=threads)
        else:
            cpu_text = cpu or "—"
        self.hw_values["cpu"].configure(text=cpu_text)
        free_gb = _number(hardware.get("disk_free_gb"))
        total_gb = _number(hardware.get("disk_total_gb"))
        if total_gb > 0:
            disk_text = self.t("localgen.diskValue").format(
                free=f"{free_gb:.1f}", total=f"{total_gb:.1f}"
            )
        else:
            disk_text = self.t("localgen.diskFreeOnly").format(free=f"{free_gb:.1f}")
        self.hw_values["disk"].configure(text=disk_text)
        models_root = report.get("models_root") or (
            active_install.get("models_dir") if isinstance(active_install, dict) else ""
        )
        if self._target_root is not None:
            models_root = str(self._target_root)
        self.models_dir_label.configure(text=str(models_root or "—"))
        self._configured = configured if isinstance(configured, dict) else {}
        self.refresh_backend()

        running_ok = bool(running.get("ok"))
        version = str(running.get("version") or "").strip()
        checkpoints = running.get("checkpoints")
        parts = [
            self.t("localgen.comfyInstalls").format(count=len(installs))
            if installs
            else self.t("localgen.comfyNoInstall")
        ]
        if running_ok:
            parts.append(
                self.t("localgen.comfyRunningVersion").format(version=version)
                if version
                else self.t("localgen.comfyRunning")
            )
            if isinstance(checkpoints, list):
                parts.append(self.t("localgen.comfyCheckpoints").format(count=len(checkpoints)))
        else:
            parts.append(self.t("localgen.comfyStopped"))
        self.comfy_status.configure(text=" · ".join(parts))
        if running_ok:
            self.comfy_chip.configure(
                text=self.t("localgen.chipRunning"),
                background=COLORS["success_soft"],
                foreground=COLORS["success"],
            )
        else:
            self.comfy_chip.configure(
                text=self.t("localgen.chipStopped"),
                background=COLORS["surface_alt"],
                foreground=COLORS["muted"],
            )
        install_path = ""
        if isinstance(active_install, dict):
            install_path = str(active_install.get("path") or active_install.get("root") or "")
        self.comfy_install.configure(
            text=self.t("localgen.comfyInstall").format(path=install_path)
            if install_path
            else self.t("localgen.comfyNoInstallHint")
        )
        self._apply_models(models, primary, hardware)

    def _apply_models(
        self,
        models: list[dict[str, Any]],
        primary: dict[str, Any] | None,
        hardware: dict[str, Any],
    ) -> None:
        self.models = {}
        self.model_order = []
        for model in models:
            if not isinstance(model, dict):
                continue
            model_id = str(model.get("id") or "")
            if not model_id:
                continue
            self.models[model_id] = model
            self.model_order.append(model_id)
        primary_id = str(primary.get("id") or "") if isinstance(primary, dict) else ""
        self._primary_id = primary_id or None
        self._apply_banner(primary, hardware)

        previous = self.selected
        self.model_tree.delete(*self.model_tree.get_children())
        for model_id in self.model_order:
            model = self.models[model_id]
            self.model_tree.insert(
                "",
                "end",
                iid=model_id,
                values=(
                    str(model.get("name") or model_id),
                    self._vram_text(model),
                    format_bytes(model.get("download_bytes") or model.get("size_bytes")),
                    self._status_text(model, hardware),
                ),
            )
        target = None
        for candidate in (previous, primary_id, self.model_order[0] if self.model_order else ""):
            if candidate and candidate in self.models:
                target = candidate
                break
        if target:
            self.model_tree.selection_set(target)
            self.selected = target
            self._show_detail(target)
        else:
            self.selected = None
            self._clear_detail()

    def _apply_banner(self, primary: dict[str, Any] | None, hardware: dict[str, Any]) -> None:
        if not isinstance(primary, dict) or not primary.get("id"):
            self.banner_name.configure(text=self.t("localgen.bannerNone"))
            self.banner_reason.configure(text=self.t("localgen.bannerNoneHint"))
            self.banner_button.configure(text=self.t("localgen.downloadThis"), state="disabled")
            self.banner_open_button.state(["disabled"])
            self.banner_copy_button.state(["disabled"])
            return
        self.banner_name.configure(text=str(primary.get("name") or primary.get("id")))
        self.banner_reason.configure(text=self._banner_reason(primary, hardware))
        installed = bool(primary.get("installed"))
        label = (
            self.t("localgen.connectInstalled") if installed else self.t("localgen.downloadThis")
        )
        self.banner_button.configure(
            text=label,
            state="normal",
        )
        self.banner_open_button.state(["!disabled"])
        self.banner_copy_button.state(["!disabled"])

    def _banner_reason(self, model: dict[str, Any], hardware: dict[str, Any]) -> str:
        parts: list[str] = []
        fit = str(model.get("fit") or "")
        vram = _number(hardware.get("vram_gb"))
        if fit == "great":
            parts.append(self.t("localgen.reasonGreat").format(vram=format_gb(vram)))
        elif fit == "runs":
            parts.append(
                self.t("localgen.reasonRuns").format(
                    have=format_gb(vram), recommended=format_gb(model.get("recommended_vram_gb"))
                )
            )
        elif fit == "cpu":
            parts.append(self.t("localgen.reasonCpu"))
        size = model.get("download_bytes") or model.get("size_bytes")
        if size:
            parts.append(self.t("localgen.downloadSize").format(size=format_bytes(size)))
        if model.get("installed"):
            parts.append(self.t("localgen.statusInstalled"))
        return " · ".join(parts)

    def _vram_text(self, model: dict[str, Any]) -> str:
        minimum = _number(model.get("min_vram_gb"))
        recommended = _number(model.get("recommended_vram_gb"))
        if minimum <= 0:
            return "—"
        if recommended > 0 and recommended != minimum:
            return f"{minimum:g}/{recommended:g} GB"
        return f"{minimum:g} GB"

    def _is_recommended(self, model: dict[str, Any]) -> bool:
        flag = model.get("recommended")
        if isinstance(flag, bool):
            return flag
        return bool(self._primary_id and str(model.get("id") or "") == self._primary_id)

    def _status_text(self, model: dict[str, Any], hardware: dict[str, Any]) -> str:
        installed = bool(model.get("installed"))
        if self._is_recommended(model):
            if installed:
                return self.t("localgen.statusRecommendedInstalled")
            return self.t("localgen.statusRecommended")
        if installed:
            return self.t("localgen.statusInstalled")
        fit = str(model.get("fit") or "")
        if fit == "great":
            return self.t("localgen.statusGreat")
        if fit == "runs":
            return self.t("localgen.statusRuns")
        if fit == "cpu":
            return self.t("localgen.statusCpu")
        if fit == "disk_insufficient":
            return self.t("localgen.statusNoDisk")
        vram = _number(hardware.get("vram_gb"))
        ram = _number(hardware.get("ram_gb"))
        need_vram = _number(model.get("min_vram_gb"))
        need_ram = _number(model.get("min_ram_gb"))
        has_gpu = bool(hardware.get("has_gpu")) or vram > 0
        if need_vram > 0 and not has_gpu:
            return self.t("localgen.statusNoGpu")
        if need_vram > 0 and vram < need_vram:
            return self.t("localgen.statusNoVram")
        if need_ram > 0 and ram < need_ram:
            return self.t("localgen.statusNoRam")
        return self.t("localgen.statusUnsupported")

    def refresh_backend(self) -> None:
        """Refresh the configured backend line from the live runtime config."""
        image = self.runtime.config.image
        provider = str(image.provider or "none")
        model = str(image.model or "").strip()
        if provider in {"", "none"}:
            text = self.t("localgen.backendNone")
        else:
            name = PROVIDER_NAMES.get(provider) or (
                self.t("localgen.providerDemo") if provider == "demo" else provider
            )
            text = f"{name} · {model}" if model else name
        if hasattr(self, "backend_label"):
            self.backend_label.configure(text=text)

    # -- model details --------------------------------------------------------
    def _localized(self, value: Any) -> str:
        if isinstance(value, dict):
            language = "zh" if self.app.language == "zh-CN" else "en"
            for key in (language, "zh", "en", f"{language}-CN"):
                text = value.get(key)
                if text:
                    return str(text)
            return ""
        return str(value or "")

    @staticmethod
    def _download_url(model: dict[str, Any] | None) -> str:
        if not isinstance(model, dict):
            return ""
        url = model.get("url") or model.get("file_url")
        if url:
            return str(url)
        repo = str(model.get("repo") or "").strip()
        filename = str(model.get("filename") or "").strip()
        if repo and filename:
            return f"https://huggingface.co/{repo}/resolve/main/{filename}"
        return ""

    @staticmethod
    def _download_page(model: dict[str, Any] | None) -> str:
        if not isinstance(model, dict):
            return ""
        page = model.get("download_page")
        if page:
            return str(page)
        repo = str(model.get("repo") or "").strip()
        return f"https://huggingface.co/{repo}" if repo else ""

    def _primary_model(self) -> dict[str, Any] | None:
        return self.models.get(self._primary_id) if self._primary_id else None

    def _selected_model(self) -> dict[str, Any] | None:
        return self.models.get(self.selected) if self.selected else None

    def _on_model_select(self, _event: tk.Event | None = None) -> None:
        selection = self.model_tree.selection()
        if not selection:
            return
        model_id = str(selection[0])
        if model_id not in self.models:
            return
        self.selected = model_id
        self._show_detail(model_id)

    def _show_detail(self, model_id: str) -> None:
        model = self.models.get(model_id)
        if model is None:
            self._clear_detail()
            return
        self.detail_name.configure(text=str(model.get("name") or model_id))
        summary = self._localized(model.get("summary")) or self._localized(model.get("family"))
        self.detail_summary.configure(text=summary)
        license_name = str(model.get("license") or "").strip() or self.t("localgen.licenseUnknown")
        note = str(model.get("license_note") or "").strip()
        license_text = f"{license_name} · {note}" if note else license_name
        self.detail_license.configure(text=self.t("localgen.license").format(license=license_text))
        url = self._download_url(model)
        self.link_var.set(url)
        self.detail_link.state(["readonly"])
        for button in (self.detail_copy_button, self.detail_open_button):
            button.state(["!disabled"] if url else ["disabled"])
        installed = bool(model.get("installed"))
        label = (
            self.t("localgen.connectSelected") if installed else self.t("localgen.downloadSelected")
        )
        disabled = not installed and model.get("fit") == "disk_insufficient"
        self.detail_download_button.configure(text=label)
        self.detail_download_button.state(["disabled"] if disabled else ["!disabled"])

    def _clear_detail(self) -> None:
        self.detail_name.configure(text=self.t("localgen.selectHint"))
        self.detail_summary.configure(text="")
        self.detail_license.configure(text="")
        self.link_var.set("")
        for button in (
            self.detail_copy_button,
            self.detail_open_button,
            self.detail_download_button,
        ):
            button.state(["disabled"])

    # -- user actions ---------------------------------------------------------
    def banner_action(self) -> None:
        primary = self._primary_model()
        if primary is None:
            return
        if primary.get("installed"):
            self.connect_model(str(primary.get("id")))
        else:
            self.start_download(str(primary.get("id")))

    def detail_action(self) -> None:
        model = self._selected_model()
        if model is None:
            return
        if model.get("installed"):
            self.connect_model(str(model.get("id")))
        else:
            self.start_download(str(model.get("id")))

    def copy_primary_link(self) -> None:
        self.copy_link(self._primary_model())

    def open_primary_page(self) -> None:
        self.open_page(self._primary_model())

    def copy_selected_link(self) -> None:
        self.copy_link(self._selected_model())

    def open_selected_page(self) -> None:
        self.open_page(self._selected_model())

    def copy_link(self, model: dict[str, Any] | None) -> None:
        url = self._download_url(model)
        if not url:
            self.app.set_status(self.t("localgen.linkMissing"))
            return
        with contextlib.suppress(tk.TclError):
            self.clipboard_clear()
            self.clipboard_append(url)
            self.update_idletasks()
        self.app.set_status(self.t("localgen.linkCopied"))

    def open_page(self, model: dict[str, Any] | None) -> None:
        url = self._download_page(model) or self._download_url(model)
        if not url:
            self.app.set_status(self.t("localgen.linkMissing"))
            return
        with contextlib.suppress(Exception):
            webbrowser.open(url)

    def choose_directory(self) -> None:
        initial = str(self._target_root or self.runtime.data_dir)
        chosen = filedialog.askdirectory(
            parent=self, title=self.t("localgen.dirPick"), initialdir=initial
        )
        if not chosen:
            return
        self._target_root = Path(chosen)
        self.models_dir_label.configure(text=str(self._target_root))
        self.app.set_status(self.t("localgen.dirChosen").format(path=str(self._target_root)))
        self.refresh()

    def start_download(self, model_id: str | None = None) -> None:
        model_id = model_id or self.selected or self._primary_id
        if not model_id:
            return
        service = self._service()
        if service is None:
            self.app.show_error(self.t("localgen.unavailable"))
            return
        target = self._target_root
        self._download_error = ""

        def work() -> dict[str, Any]:
            try:
                status = service.start_download(model_id, target_root=target)
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
            return {"ok": True, "status": status or {}}

        def done(outcome: dict[str, Any]) -> None:
            if self._closed:
                return
            if not outcome.get("ok"):
                message = self.t("localgen.downloadFailed").format(error=outcome.get("error") or "")
                self._download_error = message
                self._render_downloads()
                self.app.set_status(message)
                return
            status = outcome.get("status") or {}
            state = str(status.get("state") or "")
            self._active_download = model_id
            self._download_states[model_id] = state
            merged = [
                task for task in self._download_tasks if str(task.get("model_id") or "") != model_id
            ]
            merged.insert(0, status)
            self._download_tasks = merged
            self._render_downloads()
            self.app.set_status(self.t("localgen.downloadStarting"))
            if state == "done":
                self.app.set_status(
                    self.t("localgen.downloadDone").format(name=self._task_name(status))
                )
                self.refresh()
            else:
                self._schedule_poll()

        self.run_background(work, done, busy=False)

    def cancel_download(self) -> None:
        task = self._displayed_task()
        if not task:
            return
        model_id = str(task.get("model_id") or "")
        service = self._service()
        if service is None:
            return

        def work() -> dict[str, Any]:
            try:
                return {"ok": True, "status": service.cancel_download(model_id)}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}

        def done(outcome: dict[str, Any]) -> None:
            if self._closed:
                return
            if outcome.get("ok"):
                self.app.set_status(self.t("localgen.downloadCancelled"))
            else:
                message = self.t("localgen.downloadFailed").format(error=outcome.get("error") or "")
                self._download_error = message
                self._render_downloads()
                self.app.set_status(message)

        self.run_background(work, done, busy=False)

    def check_service(self) -> None:
        service = self._service()
        if service is None:
            return
        self._set_comfy_message("", "muted")

        def work() -> dict[str, Any]:
            try:
                return {"ok": True, "check": service.check(test=False)}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}

        def done(outcome: dict[str, Any]) -> None:
            if self._closed:
                return
            if outcome.get("ok"):
                self._apply_check(outcome.get("check") or {})
                check = outcome.get("check") or {}
                self.app.set_status(
                    self.t("localgen.checkAllPassed")
                    if check.get("ok")
                    else self.t("localgen.checkDone")
                )
            else:
                message = self.t("localgen.checkFailedGeneric").format(
                    error=outcome.get("error") or ""
                )
                self._set_comfy_message(message, "danger")
                self.app.set_status(message)

        self.run_background(work, done)

    def start_comfyui(self) -> None:
        service = self._service()
        if service is None:
            return
        self._set_comfy_message(self.t("localgen.serviceStarting"), "muted")

        def work() -> dict[str, Any]:
            try:
                result = service.start_comfyui()
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
            return {"ok": True, "result": result}

        def done(outcome: dict[str, Any]) -> None:
            if self._closed:
                return
            if not outcome.get("ok"):
                message = self.t("localgen.serviceFailed").format(error=outcome.get("error") or "")
                self._set_comfy_message(message, "danger")
                self.app.set_status(message)
                return
            result = outcome.get("result")
            failed = isinstance(result, dict) and result.get("ok") is False
            if failed:
                detail = str(
                    result.get("detail") or result.get("error") or result.get("message") or ""
                )
                message = self.t("localgen.serviceFailed").format(error=detail)
                self._set_comfy_message(message, "danger")
                self.app.set_status(message)
            else:
                message = self.t("localgen.serviceStarted")
                self._set_comfy_message(message, "success")
                self.app.set_status(message)
            self.refresh()

        self.run_background(work, done)

    def test_image(self) -> None:
        service = self._service()
        if service is None:
            return
        self.app.set_status(self.t("localgen.testing"))

        def work() -> dict[str, Any]:
            try:
                result = service.test_generation()
            except Exception as exc:
                result = {"ok": False, "error": str(exc)}
            if not isinstance(result, dict):
                result = {"ok": False, "error": self.t("localgen.testFailedPlain")}
            return {"result": result, "image": self._prepare_preview(result)}

        def done(outcome: dict[str, Any]) -> None:
            if self._closed:
                return
            result = outcome.get("result") or {}
            self._show_preview(result, outcome.get("image"))
            ok = bool(result.get("ok"))
            self._step_state["test"] = {
                "id": "test",
                "ok": ok,
                "detail": str(result.get("image_path") or result.get("error") or ""),
            }
            self._render_steps()
            if ok:
                self.app.set_status(self.t("localgen.testDoneStatus"))
            else:
                self.app.set_status(
                    self.t("localgen.testFailedStatus").format(
                        error=(str(result.get("error") or "") or "?")[:120]
                    )
                )

        self.run_background(work, done)

    def setup_and_test(self) -> None:
        self.connect_model(self.selected or self._primary_id)

    def connect_model(self, model_id: str | None) -> None:
        model_id = model_id or self._primary_id
        service = self._service()
        if service is None or not model_id:
            return
        persist = not bool(self.runtime.config.app.demo_mode)
        self._set_comfy_message(self.t("localgen.connectStarting"), "muted")

        def work() -> dict[str, Any]:
            try:
                setup = service.setup(model_id=model_id, start_comfyui=True, persist=persist)
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
            if not isinstance(setup, dict) or not setup.get("ok"):
                message = ""
                if isinstance(setup, dict):
                    message = str(setup.get("message") or setup.get("error") or "")
                return {
                    "ok": False,
                    "error": message or self.t("localgen.connectFailedPlain"),
                }
            try:
                check = service.check(test=True)
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
            return {
                "ok": True,
                "setup": setup,
                "check": check,
                "image": self._prepare_preview(check.get("test")),
            }

        def done(outcome: dict[str, Any]) -> None:
            if self._closed:
                return
            if not outcome.get("ok"):
                text = self.t("localgen.connectFailed").format(message=outcome.get("error") or "")
                self._set_comfy_message(text, "danger")
                self.app.set_status(text)
                return
            setup = outcome.get("setup") or {}
            check = outcome.get("check") or {}
            self._apply_check(check, outcome.get("image"))
            model = setup.get("model") if isinstance(setup, dict) else None
            if isinstance(model, dict):
                name = str(model.get("name") or model.get("id") or model_id)
            else:
                name = str(model or model_id)
            base_url = str(setup.get("base_url") or "") if isinstance(setup, dict) else ""
            if isinstance(check, dict) and check.get("ok") is False:
                text = self.t("localgen.connectCheckFailed")
                tone = "warning"
            else:
                text = self.t("localgen.connectDone").format(model=name, base_url=base_url)
                tone = "success"
            self._set_comfy_message(text, tone)
            self.app.set_status(text)
            self.refresh_backend()
            refresh = getattr(self.app, "_refresh_domain", None)
            if callable(refresh):
                refresh("settings")
            self.refresh()

        self.run_background(work, done)

    # -- downloads ------------------------------------------------------------
    def _schedule_poll(self, delay: int | None = None) -> None:
        if self._closed or self._poll_job is not None:
            return
        with contextlib.suppress(tk.TclError):
            self._poll_job = self.after(
                self.POLL_MS if delay is None else delay, self._poll_downloads
            )

    def _poll_downloads(self) -> None:
        self._poll_job = None
        if self._closed:
            return
        service = self._service()
        if service is None:
            return
        try:
            tasks = [task for task in (service.downloads() or []) if isinstance(task, dict)]
        except Exception:
            tasks = []
        self._download_tasks = tasks
        self._render_downloads()
        self._handle_download_transitions(tasks)
        if any(str(task.get("state") or "") in ACTIVE_STATES for task in tasks):
            self._schedule_poll()

    def _handle_download_transitions(self, tasks: list[dict[str, Any]]) -> None:
        previous = self._download_states
        current: dict[str, str] = {}
        for task in tasks:
            model_id = str(task.get("model_id") or "")
            if model_id:
                current[model_id] = str(task.get("state") or "")
        finished = False
        for model_id, state in current.items():
            if previous.get(model_id) not in ACTIVE_STATES:
                continue
            name = self._name_for(model_id)
            if state == "done":
                finished = True
                self.app.set_status(self.t("localgen.downloadDone").format(name=name))
            elif state == "failed":
                self.app.set_status(self.t("localgen.downloadFailedStatus").format(name=name))
            elif state == "cancelled":
                self.app.set_status(self.t("localgen.downloadCancelled"))
        for model_id, state in previous.items():
            if state in ACTIVE_STATES and model_id not in current:
                finished = True
        self._download_states = current
        if finished:
            self.refresh()

    def _displayed_task(self) -> dict[str, Any] | None:
        tasks = self._download_tasks
        if not tasks:
            return None
        if self._active_download:
            for task in tasks:
                if str(task.get("model_id") or "") == self._active_download:
                    return task
        for task in tasks:
            if str(task.get("state") or "") in ACTIVE_STATES:
                return task
        return tasks[-1]

    def _task_name(self, task: dict[str, Any]) -> str:
        name = str(task.get("name") or "").strip()
        if name:
            return name
        model_id = str(task.get("model_id") or "")
        model = self.models.get(model_id)
        if model:
            return str(model.get("name") or model_id)
        return model_id or "—"

    def _name_for(self, model_id: str) -> str:
        model = self.models.get(model_id)
        if model:
            return str(model.get("name") or model_id)
        return model_id

    def _task_choice(self, task: dict[str, Any]) -> str:
        name = self._task_name(task)
        percent = self._task_percent(task)
        state = str(task.get("state") or "")
        if state == "done":
            return f"{name} · 100%"
        return f"{name} · {percent:.0f}%"

    @staticmethod
    def _task_percent(task: dict[str, Any]) -> float:
        percent = _number(task.get("percent"))
        if percent <= 0:
            total = _number(task.get("total"))
            done = _number(task.get("bytes"))
            if total > 0:
                percent = done / total * 100
        return max(0.0, min(100.0, percent))

    def _download_picked(self, _event: tk.Event | None = None) -> None:
        index = self.download_picker.current()
        if 0 <= index < len(self._download_tasks):
            self._active_download = str(self._download_tasks[index].get("model_id") or "")
            self._render_downloads()

    def _render_downloads(self) -> None:
        if not hasattr(self, "download_progress"):
            return
        tasks = self._download_tasks
        if len(tasks) > 1:
            choices = [self._task_choice(task) for task in tasks]
            self.download_picker["values"] = choices
            current = self._displayed_task()
            if current is not None:
                self.download_picker.set(self._task_choice(current))
            if not self.download_picker.winfo_manager():
                self.download_picker.pack(side="left", padx=(8, 0))
        else:
            self.download_picker.pack_forget()
        task = self._displayed_task()
        if task is None:
            self.download_label.configure(text=self.t("localgen.downloadIdle"))
            self.download_info.configure(text="")
            self.download_progress.configure(value=0)
            self.cancel_button.state(["disabled"])
            self._set_download_error(self._download_error)
            return
        state = str(task.get("state") or "")
        percent = self._task_percent(task)
        self.download_progress.configure(value=percent)
        self.download_label.configure(
            text=self.t("localgen.downloadTask").format(name=self._task_name(task))
        )
        total = _number(task.get("total")) or _number(
            (self.models.get(str(task.get("model_id") or "")) or {}).get("size_bytes")
        )
        done = _number(task.get("bytes"))
        if state == "queued":
            info = self.t("localgen.downloadQueued")
        elif state == "done":
            info = self.t("localgen.downloadInfoDone").format(total=format_bytes(total or done))
        elif state == "cancelled":
            info = self.t("localgen.downloadCancelled")
        else:
            speed = _number(task.get("speed_bps"))
            eta = self._format_eta(task.get("eta_seconds"))
            info = self.t("localgen.downloadInfo").format(
                percent=f"{percent:.0f}",
                done=format_bytes(done),
                total=format_bytes(total),
                speed=format_bytes(speed) if speed > 0 else "—",
                eta=eta,
            )
        self.download_info.configure(text=info)
        self.cancel_button.state(["!disabled"] if state in ACTIVE_STATES else ["disabled"])
        error = ""
        if state == "failed":
            detail = str(task.get("error") or "").strip()
            error = self.t("localgen.downloadFailed").format(error=detail or "?")
            url = self._download_url(self.models.get(str(task.get("model_id") or "")))
            if url:
                error = f"{error}  {self.t('localgen.manualLink')}: {url}"
        elif self._download_error:
            error = self._download_error
        self._set_download_error(error)

    def _set_download_error(self, text: str) -> None:
        if text:
            self.download_error.configure(text=text)
            if not self.download_error.winfo_manager():
                self.download_error.pack(fill="x", pady=(3, 0))
        else:
            self.download_error.pack_forget()

    def _format_eta(self, value: Any) -> str:
        if value is None:
            return self.t("localgen.etaUnknown")
        seconds = _number(value, -1)
        if seconds < 0:
            return self.t("localgen.etaUnknown")
        total = int(seconds)
        if total >= 3600:
            hours, remainder = divmod(total, 3600)
            minutes, secs = divmod(remainder, 60)
            return self.t("localgen.etaHours").format(hours=hours, minutes=minutes, seconds=secs)
        if total >= 60:
            minutes, secs = divmod(total, 60)
            return self.t("localgen.etaMinutes").format(minutes=minutes, seconds=secs)
        return self.t("localgen.etaSeconds").format(seconds=total)

    # -- checks and test image ------------------------------------------------
    def _set_comfy_message(self, text: str, tone: str) -> None:
        style = {
            "success": "CardOk.TLabel",
            "danger": "CardDanger.TLabel",
            "warning": "CardWarn.TLabel",
            "muted": "CardMuted.TLabel",
        }.get(tone, "CardMuted.TLabel")
        self.comfy_message.configure(text=text, style=style)
        if text:
            if not self.comfy_message.winfo_manager():
                self.comfy_message.pack(anchor="w", pady=(2, 0), after=self.comfy_install)
        else:
            self.comfy_message.pack_forget()

    def _apply_check(self, check: dict[str, Any], image: Any = None) -> None:
        check = check if isinstance(check, dict) else {}
        steps = check.get("steps") or []
        state: dict[str, dict[str, Any]] = {}
        for step in steps:
            if not isinstance(step, dict):
                continue
            step_id = str(step.get("id") or "")
            if step_id:
                state[step_id] = step
        for step_id in STEP_IDS:
            state.setdefault(step_id, {"id": step_id, "ok": None, "detail": ""})
        result = check.get("test")
        if isinstance(result, dict) and result:
            # Not every backend reports the test as a fifth check step, so mirror the
            # test result into the step list here for the "connect and test" flow.
            state["test"] = {
                "id": "test",
                "ok": bool(result.get("ok")),
                "detail": str(result.get("image_path") or result.get("error") or ""),
            }
        self._step_state = state
        self._render_steps()
        if isinstance(result, dict) and result:
            self._show_preview(result, image)

    def _set_step(self, step_id: str, ok: bool | None, detail: str = "") -> None:
        self._step_state[step_id] = {"id": step_id, "ok": ok, "detail": detail}
        self._render_steps()

    def _render_steps(self) -> None:
        if not hasattr(self, "step_labels"):
            return
        for step_id in STEP_IDS:
            label = self.step_labels.get(step_id)
            if label is None:
                continue
            state = self._step_state.get(step_id) or {}
            name = self.t(f"localgen.step.{step_id}")
            ok = state.get("ok")
            if ok is True:
                label.configure(
                    text=self.t("localgen.stepOk").format(name=name),
                    foreground=COLORS["success"],
                )
            elif ok is False:
                label.configure(
                    text=self.t("localgen.stepFail").format(name=name),
                    foreground=COLORS["danger"],
                )
            else:
                label.configure(text=f"· {name}", foreground=COLORS["subtle"])
        failed = [
            step_id
            for step_id in STEP_IDS
            if (self._step_state.get(step_id) or {}).get("ok") is False
        ]
        checked = any(
            (self._step_state.get(step_id) or {}).get("ok") is not None for step_id in STEP_IDS
        )
        detail = ""
        tone = "muted"
        if failed:
            step_id = failed[0]
            state = self._step_state.get(step_id) or {}
            name = self.t(f"localgen.step.{step_id}")
            raw = str(state.get("detail") or "").strip()
            detail = self.t("localgen.checkFailed").format(step=name, detail=raw[:160] or "—")
            tone = "warning"
        elif not checked:
            detail = self.t("localgen.checkNotRun")
        elif all(
            (self._step_state.get(step_id) or {}).get("ok") is True for step_id in REQUIRED_STEPS
        ):
            if (self._step_state.get("test") or {}).get("ok") is True:
                detail = self.t("localgen.checkAllPassed")
            else:
                detail = self.t("localgen.checkRequiredPassed")
        else:
            detail = self.t("localgen.checkPending")
        self.check_detail.configure(text=detail)
        if tone == "warning":
            self.check_detail.configure(style="CardWarn.TLabel")
        else:
            self.check_detail.configure(style="CardMuted.TLabel")

    def _prepare_preview(self, result: Any) -> Any:
        if not isinstance(result, dict) or not result.get("ok"):
            return None
        path = result.get("image_path")
        if not path:
            return None
        try:
            with Image.open(path) as source:
                image = source.copy()
        except (OSError, ValueError):
            return None
        image.thumbnail((self.PREVIEW_SIZE, self.PREVIEW_SIZE))
        return image

    def _show_preview(self, result: dict[str, Any], image: Any = None) -> None:
        result = result if isinstance(result, dict) else {}
        self._preview_result = result
        if image is not None:
            with contextlib.suppress(tk.TclError):
                self.preview_image = ImageTk.PhotoImage(image, master=self.preview)
                self.preview.configure(image=self.preview_image, text="")
        if result.get("ok"):
            width = result.get("width")
            height = result.get("height")
            seconds = result.get("elapsed_seconds")
            if width and height and isinstance(seconds, (int, float)):
                text = self.t("localgen.testDone").format(
                    width=width, height=height, seconds=f"{float(seconds):.1f}"
                )
            elif width and height:
                text = self.t("localgen.testDonePlain").format(width=width, height=height)
            else:
                text = self.t("localgen.testDoneSimple")
            self.preview_result.configure(text=text, style="CardOk.TLabel")
        else:
            detail = str(result.get("error") or "").strip()[:140]
            if not detail:
                detail = self.t("localgen.testFailedPlain")
            self.preview_result.configure(
                text=self.t("localgen.testFailed").format(error=detail),
                style="CardDanger.TLabel",
            )
