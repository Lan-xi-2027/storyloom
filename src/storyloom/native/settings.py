"""Native provider configuration and portable backup controls."""

from __future__ import annotations

import os
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from storyloom.config import StoryConfig
from storyloom.desktop.config import desktop_config, save_desktop_config
from storyloom.desktop.state import set_demo

from .widgets import Page


class SettingsPage(Page):
    def _build(self) -> None:
        self.heading(self.t("nav.settings"), self.t("settings.subtitle"))
        self.form = ttk.Frame(self)
        self.form.pack(fill="x")
        self._row_index = 0
        self.language = self._combo(
            "common.language", ["auto", "zh-CN", "en-US"], self.runtime.config.app.language
        )
        self.provider = self._combo(
            "settings.provider",
            ["openai_compatible", "anthropic", "demo"],
            self.runtime.config.llm.provider,
        )
        self.preset = self._combo(
            "settings.preset",
            [
                "custom",
                "openai",
                "moonshot",
                "deepseek",
                "openrouter",
                "ollama",
                "llamacpp",
                "lmstudio",
            ],
            self.runtime.config.llm.preset,
        )
        self.base_url = self._entry("settings.baseUrl", self.runtime.config.llm.base_url)
        self.model = self._entry("settings.model", self.runtime.config.llm.model)
        self.api_key = self._entry("settings.apiKey", "", secret=True)
        notice = ttk.Label(
            self.form, text=self.t("settings.keyNotice"), style="Subtitle.TLabel", wraplength=850
        )
        notice.grid(row=self._row_index, column=0, columnspan=2, sticky="w", pady=(0, 12))
        self._row_index += 1
        self.image_provider = self._combo(
            "settings.imageProvider",
            ["none", "comfyui", "a1111", "demo"],
            self.runtime.config.image.provider,
        )
        self.image_url = self._entry("settings.imageUrl", self.runtime.config.image.base_url)
        buttons = ttk.Frame(self)
        buttons.pack(fill="x", pady=(8, 18))
        ttk.Button(buttons, text=self.t("settings.test"), command=self.test).pack(side="left")
        ttk.Button(
            buttons, text=self.t("settings.save"), style="Accent.TButton", command=self.save
        ).pack(side="left", padx=6)
        ttk.Button(buttons, text=self.t("settings.demo"), command=self.use_demo).pack(side="left")
        ttk.Label(
            self,
            text=self.t("settings.demoNotice"),
            style="Subtitle.TLabel",
            wraplength=850,
        ).pack(anchor="w", pady=(0, 20))
        backup = ttk.LabelFrame(self, text="Backup / 备份", padding=16)
        backup.pack(fill="x")
        ttk.Button(backup, text=self.t("settings.backup"), command=self.export_backup).pack(
            side="left"
        )
        ttk.Button(backup, text=self.t("settings.restore"), command=self.restore_backup).pack(
            side="left", padx=8
        )
        ttk.Label(
            self,
            text=f"{self.t('images.openFolder')}: {self.runtime.data_dir}",
            style="Subtitle.TLabel",
        ).pack(anchor="w", pady=(18, 0))

    def _row(self, key: str) -> int:
        row = self._row_index
        self._row_index += 2
        ttk.Label(self.form, text=self.t(key), style="FieldLabel.TLabel").grid(
            row=row, column=0, sticky="w", padx=(0, 16), pady=6
        )
        return row

    def _entry(self, key: str, value: str, *, secret: bool = False) -> ttk.Entry:
        row = self._row(key)
        widget = ttk.Entry(self.form, width=68, show="•" if secret else "")
        widget.insert(0, value)
        widget.grid(row=row, column=1, sticky="ew", pady=6)
        return widget

    def _combo(self, key: str, values: list[str], selected: str) -> ttk.Combobox:
        row = self._row(key)
        widget = ttk.Combobox(self.form, values=values, state="readonly", width=65)
        widget.set(selected)
        widget.grid(row=row, column=1, sticky="ew", pady=6)
        return widget

    def candidate(self) -> StoryConfig:
        current = self.runtime.config
        raw = current.model_dump(exclude={"source_path", "configured"})
        raw["app"].update(
            {
                "language": self.language.get(),
                "data_dir": str(self.runtime.data_dir),
                "demo_mode": self.provider.get() == "demo",
            }
        )
        raw["llm"].update(
            {
                "provider": self.provider.get(),
                "preset": self.preset.get(),
                "base_url": self.base_url.get().strip(),
                "model": self.model.get().strip(),
            }
        )
        raw["image"].update(
            {"provider": self.image_provider.get(), "base_url": self.image_url.get().strip()}
        )
        raw["configured"] = True
        config = StoryConfig.model_validate(raw)
        config.configured = True
        key = self.api_key.get()
        if key:
            os.environ[config.llm.api_key_env] = key
        return config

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
        try:
            config = self.candidate()
            save_desktop_config(config)
            set_demo(config.app.demo_mode)
        except (OSError, ValueError) as exc:
            self.app.show_error(str(exc))
            return
        self.api_key.delete(0, "end")
        self.app.apply_config(config)
        self.app.set_status(self.t("settings.saved"))

    def use_demo(self) -> None:
        set_demo(True)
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

        def work() -> dict[str, Any]:
            content = Path(filename).read_bytes()
            if len(content) > 1024 * 1024 * 1024:
                raise ValueError("Backup exceeds the 1 GiB limit.")
            return self.runtime.restore_backup(content)

        def done(_result: dict[str, Any]) -> None:
            self.app.refresh_data()
            self.app.set_status(self.t("settings.restoreDone"))

        self.run_background(work, done)
