"""Native provider configuration and portable backup controls."""

from __future__ import annotations

import os
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from storyloom.config import StoryConfig
from storyloom.desktop.config import desktop_config, save_desktop_config
from storyloom.desktop.paths import working_directory
from storyloom.desktop.state import set_demo
from storyloom.providers.llm.catalog import preset_entries, preset_for
from storyloom.secrets import SecretStoreError

from .widgets import COLORS, Card, Page, ScrollableFrame, section_title

CATEGORY_LABELS = {
    "zh-CN": {"commercial": "商用", "local": "本地", "custom": "自定义"},
    "en-US": {"commercial": "commercial", "local": "local", "custom": "custom"},
}


class SettingsPage(Page):
    def _build(self) -> None:
        self.heading(self.t("nav.settings"), self.t("settings.subtitle"))
        language = self.app.language
        labels = CATEGORY_LABELS.get(language, CATEGORY_LABELS["en-US"])
        self._preset_entries: dict[str, dict[str, Any]] = {}
        for entry in preset_entries():
            label = entry["label"]["zh" if language == "zh-CN" else "en"]
            display = f"{label}  ·  {labels.get(entry['category'], entry['category'])}"
            self._preset_entries[display] = entry
        current = self.runtime.config
        current_entry = preset_for(current.llm.preset)
        current_label = current_entry["label"]["zh" if language == "zh-CN" else "en"]
        category_label = labels.get(current_entry["category"], current_entry["category"])
        current_display = f"{current_label}  ·  {category_label}"

        self.scroll = ScrollableFrame(self)
        self.scroll.pack(fill="both", expand=True)
        self.form = self.scroll.inner
        self.form.columnconfigure(0, weight=3, uniform="settings")
        self.form.columnconfigure(1, weight=2, uniform="settings")

        llm_card = Card(self.form, padding=18)
        llm_card.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 12))
        self._build_llm_section(llm_card.body, current, current_display)

        image_card = Card(self.form, padding=18)
        image_card.grid(row=1, column=0, sticky="nsew", padx=(0, 12), pady=(0, 12))
        self._build_image_section(image_card.body, current)

        interface_card = Card(self.form, padding=18)
        interface_card.grid(row=1, column=1, sticky="nsew", pady=(0, 12))
        self._build_interface_section(interface_card.body, current)

        backup_card = Card(self.form, padding=18)
        backup_card.grid(row=2, column=0, columnspan=2, sticky="ew")
        self._build_backup_section(backup_card.body)

    def _build_llm_section(
        self, body: tk.Frame, current: StoryConfig, current_display: str
    ) -> None:
        header = tk.Frame(body, background=COLORS["surface"])
        header.pack(fill="x", pady=(0, 4))
        section_title(header, self.t("settings.llmSection")).pack(side="left")
        ttk.Label(header, text=self.t("settings.presetHint"), style="CardMuted.TLabel").pack(
            side="right"
        )
        grid = tk.Frame(body, background=COLORS["surface"])
        grid.pack(fill="x", pady=(10, 0))
        grid.columnconfigure(1, weight=1)

        ttk.Label(grid, text=self.t("settings.preset"), style="CardLabel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 12), pady=5
        )
        self.preset = ttk.Combobox(grid, state="readonly", values=list(self._preset_entries))
        self.preset.set(current_display)
        self.preset.grid(row=0, column=1, columnspan=3, sticky="ew", pady=5)
        self.preset.bind("<<ComboboxSelected>>", self._preset_selected)

        ttk.Label(grid, text=self.t("settings.provider"), style="CardLabel.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 12), pady=5
        )
        self.provider = ttk.Combobox(
            grid, state="readonly", values=["openai_compatible", "anthropic", "demo"]
        )
        self.provider.set(current.llm.provider)
        self.provider.grid(row=1, column=1, columnspan=3, sticky="ew", pady=5)

        ttk.Label(grid, text=self.t("settings.chatPath"), style="CardLabel.TLabel").grid(
            row=2, column=0, sticky="w", padx=(0, 12), pady=5
        )
        self.chat_path = ttk.Entry(grid)
        self.chat_path.insert(0, current.llm.chat_path)
        self.chat_path.grid(row=2, column=1, columnspan=3, sticky="ew", pady=5)

        ttk.Label(grid, text=self.t("settings.baseUrl"), style="CardLabel.TLabel").grid(
            row=3, column=0, sticky="w", padx=(0, 12), pady=5
        )
        self.base_url = ttk.Entry(grid)
        self.base_url.insert(0, current.llm.base_url)
        self.base_url.grid(row=3, column=1, columnspan=3, sticky="ew", pady=5)

        ttk.Label(grid, text=self.t("settings.model"), style="CardLabel.TLabel").grid(
            row=4, column=0, sticky="w", padx=(0, 12), pady=5
        )
        model_row = tk.Frame(grid, background=COLORS["surface"])
        model_row.grid(row=4, column=1, columnspan=3, sticky="ew", pady=5)
        self.model = ttk.Combobox(model_row, values=[], state="normal")
        self.model.set(current.llm.model)
        self.model.pack(side="left", fill="x", expand=True)
        ttk.Button(model_row, text=self.t("settings.fetchModels"), command=self.fetch_models).pack(
            side="left", padx=(8, 0)
        )

        ttk.Label(grid, text=self.t("settings.apiKey"), style="CardLabel.TLabel").grid(
            row=5, column=0, sticky="w", padx=(0, 12), pady=5
        )
        key_row = tk.Frame(grid, background=COLORS["surface"])
        key_row.grid(row=5, column=1, columnspan=3, sticky="ew", pady=5)
        self.api_key = ttk.Entry(key_row, show="•")
        self.api_key.pack(side="left", fill="x", expand=True)
        self.key_status = ttk.Label(key_row, text="", style="CardMuted.TLabel")
        self.key_status.pack(side="left", padx=(10, 6))
        ttk.Button(
            key_row,
            text=self.t("settings.clearKey"),
            style="Ghost.TButton",
            command=self.clear_key,
        ).pack(side="left")
        ttk.Label(
            body, text=self.t("settings.keyNotice"), style="CardMuted.TLabel", wraplength=900
        ).pack(anchor="w", pady=(6, 0))

        buttons = tk.Frame(body, background=COLORS["surface"])
        buttons.pack(fill="x", pady=(12, 0))
        ttk.Button(buttons, text=self.t("settings.test"), command=self.test).pack(side="left")
        ttk.Button(
            buttons, text=self.t("settings.save"), style="Accent.TButton", command=self.save
        ).pack(side="left", padx=6)
        ttk.Button(buttons, text=self.t("settings.demo"), command=self.use_demo).pack(side="left")
        self._update_key_status()

    def _build_image_section(self, body: tk.Frame, current: StoryConfig) -> None:
        section_title(body, self.t("settings.imageSection")).pack(anchor="w", pady=(0, 10))
        grid = tk.Frame(body, background=COLORS["surface"])
        grid.pack(fill="x")
        grid.columnconfigure(1, weight=1)
        ttk.Label(grid, text=self.t("settings.imageProvider"), style="CardLabel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 12), pady=5
        )
        self.image_provider = ttk.Combobox(
            grid, state="readonly", values=["none", "comfyui", "a1111", "openai", "demo"]
        )
        self.image_provider.set(current.image.provider)
        self.image_provider.grid(row=0, column=1, sticky="ew", pady=5)
        ttk.Label(grid, text=self.t("settings.imageUrl"), style="CardLabel.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 12), pady=5
        )
        self.image_url = ttk.Entry(grid)
        self.image_url.insert(0, current.image.base_url)
        self.image_url.grid(row=1, column=1, sticky="ew", pady=5)
        ttk.Label(grid, text=self.t("settings.imageWorkflow"), style="CardLabel.TLabel").grid(
            row=2, column=0, sticky="w", padx=(0, 12), pady=5
        )
        workflow_row = tk.Frame(grid, background=COLORS["surface"])
        workflow_row.grid(row=2, column=1, sticky="ew", pady=5)
        self.image_workflow = ttk.Entry(workflow_row)
        self.image_workflow.insert(0, current.image.workflow)
        self.image_workflow.pack(side="left", fill="x", expand=True)
        ttk.Button(workflow_row, text=self.t("settings.browse"), command=self.pick_workflow).pack(
            side="left", padx=(8, 0)
        )
        ttk.Label(grid, text=self.t("settings.imageModel"), style="CardLabel.TLabel").grid(
            row=3, column=0, sticky="w", padx=(0, 12), pady=5
        )
        self.image_model = ttk.Entry(grid)
        self.image_model.insert(0, current.image.model)
        self.image_model.grid(row=3, column=1, sticky="ew", pady=5)
        self.image_auto = tk.BooleanVar(value=current.image.auto_detect)
        ttk.Checkbutton(
            grid,
            text=self.t("settings.imageAuto"),
            variable=self.image_auto,
            style="Card.TCheckbutton",
        ).grid(row=4, column=0, columnspan=2, sticky="w", pady=5)
        ttk.Label(
            body, text=self.t("settings.imageHint"), style="CardMuted.TLabel", wraplength=900
        ).pack(anchor="w", pady=(6, 0))
        ttk.Button(body, text=self.t("settings.testImage"), command=self.test_image).pack(
            anchor="w", pady=(8, 0)
        )

    def _build_interface_section(self, body: tk.Frame, current: StoryConfig) -> None:
        section_title(body, self.t("settings.interfaceSection")).pack(anchor="w", pady=(0, 10))
        grid = tk.Frame(body, background=COLORS["surface"])
        grid.pack(fill="x")
        grid.columnconfigure(1, weight=1)
        ttk.Label(grid, text=self.t("common.language"), style="CardLabel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 12), pady=5
        )
        self.language = ttk.Combobox(grid, state="readonly", values=["auto", "zh-CN", "en-US"])
        self.language.set(current.app.language)
        self.language.grid(row=0, column=1, sticky="ew", pady=5)
        ttk.Label(grid, text=self.t("images.openFolder"), style="CardLabel.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 12), pady=5
        )
        ttk.Label(
            grid,
            text=str(self.runtime.data_dir),
            style="CardMuted.TLabel",
            wraplength=280,
            justify="left",
        ).grid(row=1, column=1, sticky="w", pady=5)

    def _build_backup_section(self, body: tk.Frame) -> None:
        header = tk.Frame(body, background=COLORS["surface"])
        header.pack(fill="x", pady=(0, 8))
        section_title(header, self.t("settings.backupSection")).pack(side="left")
        buttons = tk.Frame(body, background=COLORS["surface"])
        buttons.pack(fill="x")
        ttk.Button(buttons, text=self.t("settings.backup"), command=self.export_backup).pack(
            side="left"
        )
        ttk.Button(buttons, text=self.t("settings.restore"), command=self.restore_backup).pack(
            side="left", padx=8
        )
        ttk.Label(
            body,
            text=self.t("settings.demoNotice"),
            style="CardMuted.TLabel",
            wraplength=900,
        ).pack(anchor="w", pady=(8, 0))

    def _update_key_status(self) -> None:
        present = self.runtime.has_stored_key() or bool(
            os.environ.get(self.runtime.config.llm.api_key_env)
        )
        self.key_status.configure(
            text=self.t("settings.apiKeyStored") if present else self.t("settings.apiKeyMissing"),
            style="Ok.TLabel" if present else "Warn.TLabel",
        )

    def reload_from_config(self) -> None:
        """Refill the form from the live runtime config without saving anything.

        Used after the local image page or an assistant tool rewires the image backend,
        so the form never shows (or re-saves) a stale provider.
        """
        config = self.runtime.config
        image = config.image
        self.image_provider.set(image.provider)
        self.image_url.delete(0, "end")
        self.image_url.insert(0, image.base_url)
        self.image_workflow.delete(0, "end")
        self.image_workflow.insert(0, image.workflow)
        self.image_model.delete(0, "end")
        self.image_model.insert(0, image.model)
        self.image_auto.set(bool(image.auto_detect))

        llm = config.llm
        self.provider.set(llm.provider)
        self.base_url.delete(0, "end")
        self.base_url.insert(0, llm.base_url)
        self.chat_path.delete(0, "end")
        self.chat_path.insert(0, llm.chat_path)
        self.model.set(llm.model)
        for display, entry in self._preset_entries.items():
            if entry.get("key") == llm.preset:
                self.preset.set(display)
                break
        self._update_key_status()

    def _preset_selected(self, _event: tk.Event | None = None) -> None:
        entry = self._preset_entries.get(self.preset.get())
        if not entry:
            return
        self.provider.set(entry["provider"])
        self.base_url.delete(0, "end")
        self.base_url.insert(0, entry["base_url"])
        self.chat_path.delete(0, "end")
        self.chat_path.insert(0, entry["chat_path"])
        suggested = entry.get("suggested_models") or []
        self.model["values"] = suggested
        if suggested:
            self.model.set(suggested[0])
        self.app.set_status(f"{entry['label']['zh']} · {entry['base_url'] or 'custom'}")

    def candidate(self) -> StoryConfig:
        current = self.runtime.config
        entry = self._preset_entries.get(self.preset.get())
        preset_key = entry["key"] if entry else current.llm.preset
        raw = current.model_dump(exclude={"source_path", "configured"})
        provider = self.provider.get()
        demo_mode = provider == "demo"
        root = working_directory()
        current_dir = Path(self.runtime.data_dir)
        if demo_mode:
            data_dir = str(root / "demo-data")
        elif current_dir.name == "demo-data":
            data_dir = str(root / "data")
        else:
            data_dir = str(current_dir)
        raw["app"].update(
            {
                "language": self.language.get(),
                "data_dir": data_dir,
                "demo_mode": demo_mode,
            }
        )
        raw["llm"].update(
            {
                "provider": provider,
                "preset": "custom" if provider == "demo" else preset_key,
                "base_url": self.base_url.get().strip(),
                "chat_path": self.chat_path.get().strip(),
                "model": self.model.get().strip(),
            }
        )
        raw["image"].update(
            {
                "provider": self.image_provider.get(),
                "auto_detect": bool(self.image_auto.get()),
                "base_url": self.image_url.get().strip(),
                "workflow": self.image_workflow.get().strip() or current.image.workflow,
                "model": self.image_model.get().strip(),
            }
        )
        raw["configured"] = True
        config = StoryConfig.model_validate(raw)
        config.configured = True
        key = self.api_key.get().strip()
        if key:
            os.environ[config.llm.api_key_env] = key
        return config

    def fetch_models(self) -> None:
        try:
            config = self.candidate()
        except ValueError as exc:
            self.app.show_error(str(exc))
            return
        run_config = config.llm

        def work() -> list[str]:
            return self.runtime.fetch_models(run_config)

        def done(models: list[str]) -> None:
            self.model["values"] = models
            if models and not self.model.get().strip():
                self.model.set(models[0])
            self.app.set_status(self.t("settings.modelsFetched").format(count=len(models)))

        self.run_background(work, done)

    def pick_workflow(self) -> None:
        filename = filedialog.askopenfilename(
            parent=self,
            title=self.t("settings.imageWorkflow"),
            filetypes=[("ComfyUI workflow JSON", "*.json"), ("All files", "*.*")],
        )
        if filename:
            self.image_workflow.delete(0, "end")
            self.image_workflow.insert(0, filename)

    def test_image(self) -> None:
        try:
            config = self.candidate()
        except ValueError as exc:
            self.app.show_error(str(exc))
            return
        from storyloom.native.runtime import NativeRuntime

        def work() -> dict[str, Any]:
            probe = NativeRuntime.__new__(NativeRuntime)
            probe.config = config
            result = probe.test_image()
            return {
                "result": result,
                "provider": probe.config.image.provider,
                "base_url": probe.config.image.base_url,
            }

        def done(outcome: dict[str, Any]) -> None:
            provider = outcome["provider"]
            if self.image_provider.get() == "none" and provider != "none":
                self.image_provider.set(provider)
                self.image_url.delete(0, "end")
                self.image_url.insert(0, outcome["base_url"])
                self.app.set_status(self.t("settings.imageDetected").format(provider=provider))
            result = outcome["result"]
            if not result.get("ok"):
                self.app.show_error(
                    f"{result.get('kind', 'image')} {result.get('detail') or ''}".strip()
                )
            else:
                messagebox.showinfo(
                    self.t("settings.testImage"), self.t("settings.imageOk"), parent=self
                )

        self.run_background(work, done)

    def test(self) -> None:
        try:
            config = self.candidate()
        except ValueError as exc:
            self.app.show_error(str(exc))
            return
        from storyloom.native.runtime import NativeRuntime

        def work() -> tuple[dict[str, Any], dict[str, Any]]:
            probe = NativeRuntime.__new__(NativeRuntime)
            probe.config = config
            return probe.test_llm(), probe.test_image()

        def done(results: tuple[dict[str, Any], dict[str, Any]]) -> None:
            llm, image = results
            if not llm.get("ok") or not image.get("ok"):
                self.app.show_error(f"LLM: {llm}\nImage: {image}")
            else:
                messagebox.showinfo(self.t("settings.test"), "OK / 连接成功", parent=self)

        self.run_background(work, done)

    def save(self) -> None:
        if not self.app.confirm_leave_articles():
            return
        try:
            config = self.candidate()
            key = self.api_key.get().strip()
            if key:
                self.runtime.secrets.set(config.llm.api_key_env, key)
            destination = self.runtime.config.source_path
            save_desktop_config(config, destination)
            set_demo(config.app.demo_mode)
            if key:
                os.environ[config.llm.api_key_env] = key
        except (OSError, ValueError, SecretStoreError) as exc:
            self.app.show_error(str(exc))
            return
        self.api_key.delete(0, "end")
        if self.app.apply_config(config):
            self.app.set_status(self.t("settings.saved"))

    def clear_key(self) -> None:
        self.runtime.clear_api_key()
        self.api_key.delete(0, "end")
        self._update_key_status()
        self.app.set_status(self.t("settings.keyCleared"))

    def use_demo(self) -> None:
        if not self.app.confirm_leave_articles():
            return
        try:
            set_demo(True)
        except OSError as exc:
            self.app.show_error(str(exc))
            return
        self.app.apply_config(desktop_config(demo=True))

    def export_backup(self) -> None:
        filename = filedialog.asksaveasfilename(
            parent=self,
            defaultextension=".zip",
            initialfile="storyloom-backup.zip",
            filetypes=[("ZIP backup", "*.zip")],
        )
        if not filename:
            return

        def work() -> None:
            Path(filename).write_bytes(self.runtime.export_backup())

        self.run_background(
            work, lambda _result: self.app.set_status(self.t("settings.backupDone"))
        )

    def restore_backup(self) -> None:
        filename = filedialog.askopenfilename(parent=self, filetypes=[("ZIP backup", "*.zip")])
        if not filename or not messagebox.askyesno(
            self.t("settings.restore"), self.t("settings.restoreWarning"), parent=self
        ):
            return
        if not self.app.confirm_leave_articles():
            return

        def work() -> dict[str, Any]:
            content = Path(filename).read_bytes()
            if len(content) > 1024 * 1024 * 1024:
                raise ValueError("Backup exceeds the 1 GiB limit.")
            return self.runtime.restore_backup(content)

        def done(_result: dict[str, Any]) -> None:
            self.app.refresh_data()
            self.app.set_status(self.t("settings.restoreDone"))

        self.run_background(work, done)
