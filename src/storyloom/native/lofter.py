"""Native page for the LOFTER (老福特) integration.

Three cards: account/login, draft box import, and publishing.  All browser
work happens in ``runtime.lofter`` (a ``LofterService``) on its own worker
thread; this page only calls it through ``run_background`` and never blocks
the Tk thread.  The page does not own or close the service: the runtime does.
"""

from __future__ import annotations

import contextlib
import os
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any

from .widgets import (
    COLORS,
    FONT_FAMILY,
    Card,
    Page,
    ScrollableFrame,
    get_text,
    section_title,
    set_text,
    text_widget,
)

KIND_KEYS = {
    "text": "lofter.kind.text",
    "long": "lofter.kind.long",
    "image": "lofter.kind.image",
    "video": "lofter.kind.video",
    "draft": "lofter.kind.draft",
}
IMPORT_STATUS_KEYS = {
    "imported": "lofter.importStatus.imported",
    "updated": "lofter.importStatus.updated",
    "skipped": "lofter.importStatus.skipped",
    "failed": "lofter.importStatus.failed",
}


class LofterPage(Page):
    """Login to LOFTER in a real browser, import drafts, publish articles."""

    LOGIN_TIMEOUT = 300.0
    WRAP = 860

    # -- construction -------------------------------------------------------
    def _build(self) -> None:
        self._status: dict[str, Any] = {}
        self._action_message = ""
        self._drafts: list[dict[str, Any]] = []
        self._draft_vars: dict[str, tk.BooleanVar] = {}
        self._articles: list[dict[str, Any]] = []
        self._article_choices: dict[str, dict[str, Any]] = {}
        self._chapter_choices: dict[str, dict[str, Any] | None] = {}
        self._mode_choices: dict[str, str] = {}
        self._busy: dict[str, bool] = {
            "login": False,
            "check": False,
            "logout": False,
            "drafts": False,
            "import": False,
            "publish": False,
        }
        self._drafts_message = ""
        self._import_progress = ""
        self.heading(self.t("nav.lofter"), self.t("lofter.subtitle"))
        self.scroll = ScrollableFrame(self)
        self.scroll.pack(fill="both", expand=True)
        content = self.scroll.inner
        self._build_account_card(content)
        self._build_drafts_card(content)
        self._build_publish_card(content)
        self._build_footer(content)
        self._render_status()
        self._render_drafts()
        self._render_articles()

    def _card(self, parent: tk.Misc) -> tk.Frame:
        card = Card(parent, padding=16)
        card.pack(fill="x", pady=(0, 12))
        return card.body

    def _build_account_card(self, parent: tk.Frame) -> None:
        body = self._card(parent)
        header = tk.Frame(body, background=COLORS["surface"])
        header.pack(fill="x")
        section_title(header, self.t("lofter.accountSection")).pack(side="left")
        self.account_chip = tk.Label(
            header,
            text="",
            background=COLORS["surface_alt"],
            foreground=COLORS["muted"],
            font=(FONT_FAMILY, 9, "bold"),
            padx=10,
            pady=2,
        )
        self.account_chip.pack(side="right")
        self.account_label = ttk.Label(
            body, text="", style="CardTitle.TLabel", justify="left", wraplength=self.WRAP
        )
        self.account_label.pack(anchor="w", pady=(10, 0))
        self.account_detail = ttk.Label(
            body, text="", style="CardMuted.TLabel", justify="left", wraplength=self.WRAP
        )
        self.account_detail.pack(anchor="w", pady=(3, 0))
        self.status_message = ttk.Label(
            body, text="", style="CardMuted.TLabel", justify="left", wraplength=self.WRAP
        )
        self.status_message.pack(anchor="w", pady=(4, 0))
        actions = tk.Frame(body, background=COLORS["surface"])
        actions.pack(fill="x", pady=(10, 0))
        self.login_button = ttk.Button(
            actions,
            text=self.t("lofter.loginButton"),
            style="Accent.TButton",
            command=self.login,
        )
        self.login_button.pack(side="left")
        self.check_button = ttk.Button(
            actions, text=self.t("lofter.checkButton"), command=self.check_login
        )
        self.check_button.pack(side="left", padx=(8, 0))
        self.logout_button = ttk.Button(
            actions,
            text=self.t("lofter.logoutButton"),
            style="Ghost.TButton",
            command=self.logout,
        )
        self.logout_button.pack(side="left", padx=(8, 0))
        ttk.Label(
            body,
            text=self.t("lofter.loginNotice"),
            style="CardMuted.TLabel",
            justify="left",
            wraplength=self.WRAP,
        ).pack(anchor="w", pady=(8, 0))

    def _build_drafts_card(self, parent: tk.Frame) -> None:
        body = self._card(parent)
        header = tk.Frame(body, background=COLORS["surface"])
        header.pack(fill="x")
        section_title(header, self.t("lofter.draftsSection")).pack(side="left")
        self.drafts_count_label = ttk.Label(header, text="", style="CardMuted.TLabel")
        self.drafts_count_label.pack(side="right")
        ttk.Label(
            body,
            text=self.t("lofter.draftsNotice"),
            style="CardMuted.TLabel",
            justify="left",
            wraplength=self.WRAP,
        ).pack(anchor="w", pady=(6, 0))
        actions = tk.Frame(body, background=COLORS["surface"])
        actions.pack(fill="x", pady=(8, 6))
        self.refresh_button = ttk.Button(
            actions, text=self.t("lofter.refreshDrafts"), command=self.refresh_drafts
        )
        self.refresh_button.pack(side="left")
        self.select_all_button = ttk.Button(
            actions, text=self.t("lofter.selectAll"), command=self.select_all_drafts
        )
        self.select_all_button.pack(side="left", padx=(8, 0))
        self.import_button = ttk.Button(
            actions,
            text=self.t("lofter.importSelected"),
            style="Accent.TButton",
            command=self.import_selected,
        )
        self.import_button.pack(side="left", padx=(8, 0))
        self.drafts_progress = ttk.Label(actions, text="", style="CardMuted.TLabel", justify="left")
        self.drafts_progress.pack(side="left", padx=(12, 0))
        self.drafts_message_label = ttk.Label(
            body, text="", style="CardMuted.TLabel", justify="left", wraplength=self.WRAP
        )
        self.drafts_message_label.pack(anchor="w", pady=(0, 4))
        self.drafts_list = tk.Frame(body, background=COLORS["surface"])
        self.drafts_list.pack(fill="x")
        ttk.Label(body, text=self.t("lofter.importResultLabel"), style="CardLabel.TLabel").pack(
            anchor="w", pady=(8, 3)
        )
        self.import_result = text_widget(body, height=4)
        self.import_result.pack(fill="x")

    def _build_publish_card(self, parent: tk.Frame) -> None:
        body = self._card(parent)
        section_title(body, self.t("lofter.publishSection")).pack(anchor="w")
        ttk.Label(
            body,
            text=self.t("lofter.publishNotice"),
            style="CardMuted.TLabel",
            justify="left",
            wraplength=self.WRAP,
        ).pack(anchor="w", pady=(6, 0))
        grid = tk.Frame(body, background=COLORS["surface"])
        grid.pack(fill="x", pady=(8, 0))
        grid.columnconfigure(1, weight=1)
        row = 0
        ttk.Label(grid, text=self.t("lofter.articleLabel"), style="CardLabel.TLabel").grid(
            row=row, column=0, sticky="w", padx=(0, 12), pady=4
        )
        self.article_combo = ttk.Combobox(grid, state="readonly", values=[])
        self.article_combo.grid(row=row, column=1, sticky="ew", pady=4)
        self.article_combo.bind("<<ComboboxSelected>>", self._on_article_selected)
        row += 1
        ttk.Label(grid, text=self.t("lofter.chapterLabel"), style="CardLabel.TLabel").grid(
            row=row, column=0, sticky="w", padx=(0, 12), pady=4
        )
        self.chapter_combo = ttk.Combobox(grid, state="readonly", values=[])
        self.chapter_combo.grid(row=row, column=1, sticky="ew", pady=4)
        self.chapter_combo.bind("<<ComboboxSelected>>", self._on_chapter_selected)
        row += 1
        ttk.Label(grid, text=self.t("lofter.titleLabel"), style="CardLabel.TLabel").grid(
            row=row, column=0, sticky="w", padx=(0, 12), pady=4
        )
        self.publish_title_var = tk.StringVar()
        self.publish_title_entry = ttk.Entry(grid, textvariable=self.publish_title_var)
        self.publish_title_entry.grid(row=row, column=1, sticky="ew", pady=4)
        row += 1
        ttk.Label(grid, text=self.t("lofter.tagsLabel"), style="CardLabel.TLabel").grid(
            row=row, column=0, sticky="w", padx=(0, 12), pady=4
        )
        self.publish_tags_var = tk.StringVar()
        self.publish_tags_entry = ttk.Entry(grid, textvariable=self.publish_tags_var)
        self.publish_tags_entry.grid(row=row, column=1, sticky="ew", pady=4)
        row += 1
        ttk.Label(grid, text=self.t("lofter.modeLabel"), style="CardLabel.TLabel").grid(
            row=row, column=0, sticky="w", padx=(0, 12), pady=4
        )
        self.mode_combo = ttk.Combobox(grid, state="readonly", values=[])
        self.mode_combo.grid(row=row, column=1, sticky="ew", pady=4)
        row += 1
        ttk.Label(
            grid,
            text=self.t("lofter.tagsHint"),
            style="CardMuted.TLabel",
            justify="left",
            wraplength=self.WRAP,
        ).grid(row=row, column=1, sticky="w", pady=(0, 4))
        self._mode_choices = {
            self.t("lofter.modeAssist"): "assist",
            self.t("lofter.modeDraft"): "draft",
            self.t("lofter.modeAuto"): "auto",
        }
        mode_labels = list(self._mode_choices)
        self.mode_combo.configure(values=mode_labels)
        self.mode_combo.set(mode_labels[0])
        ttk.Label(
            body,
            text=self.t("lofter.publishLimits"),
            style="CardMuted.TLabel",
            justify="left",
            wraplength=self.WRAP,
        ).pack(anchor="w", pady=(6, 0))
        actions = tk.Frame(body, background=COLORS["surface"])
        actions.pack(fill="x", pady=(8, 4))
        self.publish_button = ttk.Button(
            actions,
            text=self.t("lofter.publishButton"),
            style="Accent.TButton",
            command=self.publish,
        )
        self.publish_button.pack(side="left")
        ttk.Label(body, text=self.t("lofter.publishLogLabel"), style="CardLabel.TLabel").pack(
            anchor="w", pady=(8, 3)
        )
        self.publish_log = text_widget(body, height=5)
        self.publish_log.pack(fill="x")

    def _build_footer(self, parent: tk.Frame) -> None:
        body = self._card(parent)
        section_title(body, self.t("lofter.aboutSection")).pack(anchor="w")
        ttk.Label(
            body,
            text=self.t("lofter.aboutNotice"),
            style="CardMuted.TLabel",
            justify="left",
            wraplength=self.WRAP,
        ).pack(anchor="w", pady=(6, 0))
        self.diag_label = ttk.Label(
            body, text="", style="CardMuted.TLabel", justify="left", wraplength=self.WRAP
        )
        self.diag_label.pack(anchor="w", pady=(4, 0))
        self.profile_label = ttk.Label(
            body, text="", style="CardMuted.TLabel", justify="left", wraplength=self.WRAP
        )
        self.profile_label.pack(anchor="w", pady=(2, 0))
        actions = tk.Frame(body, background=COLORS["surface"])
        actions.pack(fill="x", pady=(8, 0))
        self.open_diag_button = ttk.Button(
            actions,
            text=self.t("lofter.openDiagDir"),
            style="Link.TButton",
            command=self.open_diagnostics_dir,
        )
        self.open_diag_button.pack(side="left")
        self.open_profile_button = ttk.Button(
            actions,
            text=self.t("lofter.openProfileDir"),
            style="Link.TButton",
            command=self.open_profile_dir,
        )
        self.open_profile_button.pack(side="left", padx=(10, 0))

    # -- service / paths ----------------------------------------------------
    def _service(self) -> Any:
        return getattr(self.runtime, "lofter", None)

    def _diagnostics_dir(self) -> Path:
        service = self._service()
        if service is not None and hasattr(service, "diagnostics_dir"):
            return Path(service.diagnostics_dir)
        return Path(self.runtime.data_dir) / "lofter" / "diagnostics"

    def _profile_dir(self) -> Path:
        service = self._service()
        if service is not None and hasattr(service, "profile_dir"):
            return Path(service.profile_dir)
        return Path(self.runtime.data_dir) / "lofter" / "browser-profile"

    # -- lifecycle ----------------------------------------------------------
    def on_show(self) -> None:
        if self._closed:
            return
        self.refresh_status()
        self.refresh_articles()

    def close(self) -> None:
        # The service is owned by the runtime (runtime.close()); only stop the page pump.
        super().close()

    # -- status rendering ---------------------------------------------------
    def _any_busy(self) -> bool:
        return any(self._busy.values())

    def _set_enabled(self, button: ttk.Button, enabled: bool) -> None:
        with contextlib.suppress(tk.TclError):
            button.state(["!disabled"] if enabled else ["disabled"])

    def _sync_buttons(self) -> None:
        status = self._status or {}
        available = bool(status.get("available"))
        logged_in = bool(status.get("logged_in"))
        running = bool(status.get("browser_running"))
        idle = not self._any_busy()
        self._set_enabled(self.login_button, available and idle)
        self._set_enabled(self.check_button, available and idle and (logged_in or running))
        self._set_enabled(self.logout_button, available and idle and (logged_in or running))
        can_drafts = available and logged_in and idle
        self._set_enabled(self.refresh_button, can_drafts)
        self._set_enabled(self.select_all_button, can_drafts and bool(self._drafts))
        selected = bool(self._selected_drafts())
        self._set_enabled(self.import_button, can_drafts and selected)
        article = self._article_choices.get(self.article_combo.get())
        self._set_enabled(
            self.publish_button, available and logged_in and idle and article is not None
        )
        self._set_enabled(self.open_diag_button, True)
        self._set_enabled(self.open_profile_button, True)

    def refresh_status(self) -> None:
        service = self._service()
        if service is None:
            self._status = {}
            self._render_status()
            return
        try:
            self._status = dict(service.status())
        except Exception as exc:
            self._status = {"available": False, "logged_in": False, "message": str(exc)}
        self._render_status()

    def _render_status(self) -> None:
        service = self._service()
        status = self._status or {}
        available = bool(status.get("available"))
        logged_in = bool(status.get("logged_in"))
        running = bool(status.get("browser_running"))
        account = status.get("account") or {}
        nick = str(account.get("nick_name") or "").strip()
        blog = str(account.get("blog_name") or "").strip()
        blog_id = str(account.get("blog_id") or "").strip()
        if service is None:
            self.account_chip.configure(
                text=self.t("lofter.chipUnavailable"),
                background=COLORS["warning_soft"],
                foreground=COLORS["warning"],
            )
            self.account_label.configure(text=self.t("lofter.unavailableTitle"))
            self.account_detail.configure(text=self.t("lofter.serviceMissing"))
            self.status_message.configure(text="")
            self.diag_label.configure(
                text=self.t("lofter.diagnosticsPath").format(path=str(self._diagnostics_dir()))
            )
            self.profile_label.configure(
                text=self.t("lofter.profilePath").format(path=str(self._profile_dir()))
            )
            self._sync_buttons()
            return
        if not available:
            self.account_chip.configure(
                text=self.t("lofter.chipUnavailable"),
                background=COLORS["warning_soft"],
                foreground=COLORS["warning"],
            )
            self.account_label.configure(text=self.t("lofter.unavailableTitle"))
            self.account_detail.configure(
                text=str(status.get("message") or self.t("lofter.unavailable"))
            )
        elif logged_in:
            self.account_chip.configure(
                text=self.t("lofter.chipLoggedIn"),
                background=COLORS["success_soft"],
                foreground=COLORS["success"],
            )
            self.account_label.configure(text=nick or blog or self.t("lofter.accountUnknown"))
            details: list[str] = []
            if blog:
                details.append(self.t("lofter.accountBlog").format(value=blog))
            if nick and nick != blog:
                details.append(self.t("lofter.accountNick").format(value=nick))
            if blog_id:
                details.append(self.t("lofter.accountId").format(value=blog_id))
            if not details:
                details.append(self.t("lofter.accountUnknownDetail"))
            if running:
                details.append(self.t("lofter.browserOpen"))
            self.account_detail.configure(text=" · ".join(details))
        else:
            self.account_chip.configure(
                text=self.t("lofter.chipLoggedOut"),
                background=COLORS["surface_alt"],
                foreground=COLORS["muted"],
            )
            self.account_label.configure(text=self.t("lofter.notLoggedIn"))
            self.account_detail.configure(
                text=self.t("lofter.waitingForLogin")
                if running
                else str(status.get("message") or self.t("lofter.loginNotice"))
            )
        self.status_message.configure(text=self._action_message or str(status.get("message") or ""))
        self.diag_label.configure(
            text=self.t("lofter.diagnosticsPath").format(path=str(self._diagnostics_dir()))
        )
        self.profile_label.configure(
            text=self.t("lofter.profilePath").format(path=str(self._profile_dir()))
        )
        self._sync_buttons()

    # -- account actions ----------------------------------------------------
    def _service_or_error(self) -> Any:
        service = self._service()
        if service is None:
            message = self.t("lofter.serviceMissing")
            self.app.set_status(message)
            messagebox.showwarning(self.t("lofter.accountSection"), message, parent=self)
            return None
        if not self._status.get("available"):
            message = str(self._status.get("message") or self.t("lofter.unavailable"))
            self.app.set_status(message)
            messagebox.showwarning(self.t("lofter.accountSection"), message, parent=self)
            return None
        return service

    def login(self) -> None:
        service = self._service_or_error()
        if service is None or self._busy["login"]:
            return
        self._busy["login"] = True
        self._action_message = self.t("lofter.loginWaiting")
        self._render_status()
        self.app.set_status(self.t("lofter.loginWaiting"))
        timeout = float(self.LOGIN_TIMEOUT)

        def work() -> dict[str, Any]:
            try:
                result = service.open_login(timeout=timeout)
                return {"ok": True, "result": result or {}}
            except Exception as exc:  # shown inline and in a dialog
                return {"ok": False, "error": str(exc)}

        def done(outcome: dict[str, Any]) -> None:
            self._busy["login"] = False
            if self._closed:
                return
            self.refresh_status()
            if outcome.get("ok"):
                account = (outcome.get("result") or {}).get("account") or {}
                name = str(account.get("nick_name") or account.get("blog_name") or "").strip()
                message = (
                    self.t("lofter.loginSuccess").format(account=name)
                    if name
                    else self.t("lofter.loginSuccessNoName")
                )
                self._action_message = message
                self.app.set_status(message)
                self._render_status()
                self._append_publish_log(message)
            else:
                error = str(outcome.get("error") or "")
                message = self.t("lofter.loginFailed").format(error=error)
                self._action_message = message
                self.refresh_status()
                self.app.set_status(message)
                messagebox.showwarning(self.t("lofter.loginTitle"), message, parent=self)

        self.run_background(work, done, busy=False)

    def check_login(self) -> None:
        service = self._service_or_error()
        if service is None or self._busy["check"]:
            return
        self._busy["check"] = True
        self._action_message = self.t("lofter.checkRunning")
        self._render_status()
        self.app.set_status(self.t("lofter.checkRunning"))

        def work() -> dict[str, Any]:
            try:
                return {"ok": True, "result": service.check_login() or {}}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}

        def done(outcome: dict[str, Any]) -> None:
            self._busy["check"] = False
            if self._closed:
                return
            if outcome.get("ok"):
                self._status = dict(outcome.get("result") or {})
                self._action_message = str(
                    self._status.get("message") or self.t("lofter.checkDone")
                )
                self.app.set_status(self._action_message)
            else:
                self._action_message = self.t("lofter.checkFailed").format(
                    error=outcome.get("error") or ""
                )
                self.refresh_status()
                self.app.set_status(self._action_message)
            self._render_status()
            self._sync_buttons()

        self.run_background(work, done, busy=False)

    def logout(self) -> None:
        service = self._service_or_error()
        if service is None or self._busy["logout"]:
            return
        if not messagebox.askyesno(
            self.t("lofter.logoutConfirmTitle"),
            self.t("lofter.logoutConfirm"),
            parent=self,
        ):
            return
        self._busy["logout"] = True
        self._action_message = self.t("lofter.logoutRunning")
        self._render_status()

        def work() -> dict[str, Any]:
            try:
                return {"ok": True, "result": service.logout() or {}}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}

        def done(outcome: dict[str, Any]) -> None:
            self._busy["logout"] = False
            if self._closed:
                return
            if outcome.get("ok"):
                self._status = dict(outcome.get("result") or {})
                self._drafts = []
                self._action_message = self.t("lofter.logoutDone")
                self._render_drafts()
                self.app.set_status(self._action_message)
            else:
                self._action_message = self.t("lofter.logoutFailed").format(
                    error=outcome.get("error") or ""
                )
                self.refresh_status()
                self.app.set_status(self._action_message)
            self._render_status()
            self._sync_buttons()

        self.run_background(work, done, busy=False)

    # -- drafts -------------------------------------------------------------
    def _format_time(self, value: Any) -> str:
        text = str(value or "").strip()
        if not text:
            return ""
        text = text.replace("T", " ").replace("+00:00", "").replace("+08:00", "")
        return text[:19]

    def _draft_meta_text(self, draft: dict[str, Any]) -> str:
        parts: list[str] = []
        kind = str(draft.get("kind") or "draft").strip()
        kind_text = self.t(KIND_KEYS[kind]) if kind in KIND_KEYS else kind
        if kind_text:
            parts.append(kind_text)
        updated = self._format_time(draft.get("updated_at"))
        if updated:
            parts.append(self.t("lofter.updatedShort").format(time=updated))
        word_count = draft.get("word_count")
        if isinstance(word_count, int) and not isinstance(word_count, bool):
            parts.append(self.t("lofter.wordsShort").format(count=word_count))
        return " · ".join(parts)

    def _render_drafts(self) -> None:
        for widget in self.drafts_list.winfo_children():
            widget.destroy()
        self._draft_vars = {}
        if not self._drafts:
            tk.Label(
                self.drafts_list,
                text=self.t("lofter.draftsEmpty"),
                background=COLORS["surface"],
                foreground=COLORS["subtle"],
                font=(FONT_FAMILY, 9),
                anchor="w",
            ).pack(fill="x", pady=6)
        else:
            for draft in self._drafts:
                remote_id = str(draft.get("id") or "")
                variable = tk.BooleanVar(value=False)
                self._draft_vars[remote_id] = variable
                row = tk.Frame(
                    self.drafts_list,
                    background=COLORS["surface_alt"],
                    highlightthickness=1,
                    highlightbackground=COLORS["line"],
                )
                row.pack(fill="x", pady=2)
                tk.Checkbutton(
                    row,
                    variable=variable,
                    background=COLORS["surface_alt"],
                    activebackground=COLORS["surface_alt"],
                    selectcolor=COLORS["surface"],
                    highlightthickness=0,
                    bd=0,
                    command=self._sync_buttons,
                ).pack(side="left", padx=(8, 4), pady=4)
                title = str(draft.get("title") or "").strip() or self.t("lofter.untitledDraft")
                tk.Label(
                    row,
                    text=title,
                    background=COLORS["surface_alt"],
                    foreground=COLORS["ink"],
                    font=(FONT_FAMILY, 10),
                    anchor="w",
                    justify="left",
                ).pack(side="left", fill="x", expand=True, pady=4)
                tk.Label(
                    row,
                    text=self._draft_meta_text(draft),
                    background=COLORS["surface_alt"],
                    foreground=COLORS["muted"],
                    font=(FONT_FAMILY, 9),
                    anchor="e",
                ).pack(side="right", padx=(6, 10), pady=4)
        self.drafts_count_label.configure(
            text=self.t("lofter.draftsCount").format(count=len(self._drafts))
        )
        self.drafts_message_label.configure(text=self._drafts_message)
        self.drafts_progress.configure(text=self._import_progress)
        self._sync_buttons()

    def _selected_drafts(self) -> list[dict[str, Any]]:
        chosen: list[dict[str, Any]] = []
        for draft in self._drafts:
            remote_id = str(draft.get("id") or "")
            variable = self._draft_vars.get(remote_id)
            if variable is not None and variable.get():
                chosen.append(draft)
        return chosen

    def select_all_drafts(self) -> None:
        for variable in self._draft_vars.values():
            variable.set(True)
        self._sync_buttons()

    def refresh_drafts(self) -> None:
        service = self._service_or_error()
        if service is None or self._any_busy():
            return
        if not self._status.get("logged_in"):
            message = self.t("lofter.loginFirst")
            self.app.set_status(message)
            self._drafts_message = message
            self._render_drafts()
            return
        self._busy["drafts"] = True
        self._drafts_message = self.t("lofter.draftsLoading")
        self._import_progress = ""
        self._render_drafts()
        self.app.set_status(self.t("lofter.draftsLoading"))

        def work() -> dict[str, Any]:
            try:
                return {"ok": True, "drafts": service.list_drafts() or []}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}

        def done(outcome: dict[str, Any]) -> None:
            self._busy["drafts"] = False
            if self._closed:
                return
            if outcome.get("ok"):
                drafts = [
                    dict(item)
                    for item in (outcome.get("drafts") or [])
                    if isinstance(item, dict) and item.get("id") is not None
                ]
                self._drafts = drafts
                self._drafts_message = self.t("lofter.draftsLoaded").format(count=len(drafts))
                self.app.set_status(self._drafts_message)
            else:
                self._drafts_message = self.t("lofter.draftsFailed").format(
                    error=outcome.get("error") or ""
                )
                self.app.set_status(self._drafts_message)
                self._app_show_error(str(outcome.get("error") or self._drafts_message))
            self.refresh_status()
            self._render_drafts()

        self.run_background(work, done, busy=False)

    def _app_show_error(self, message: str) -> None:
        with contextlib.suppress(Exception):
            self.app.show_error(message)

    def _on_import_progress(self, index: int, total: int, item: dict[str, Any]) -> None:
        if self._closed:
            return
        title = str(item.get("title") or item.get("remote_id") or "")
        self._import_progress = self.t("lofter.importProgress").format(
            current=index, total=total, title=title
        )
        self.drafts_progress.configure(text=self._import_progress)

    def _format_import_result(self, item: dict[str, Any]) -> str:
        status = str(item.get("status") or "failed")
        label = self.t(IMPORT_STATUS_KEYS[status]) if status in IMPORT_STATUS_KEYS else status
        title = str(item.get("title") or "").strip() or self.t("lofter.untitledDraft")
        line = f"{label} · {title}"
        article_id = item.get("article_id")
        if article_id is not None:
            line += " → " + self.t("lofter.articleRef").format(id=article_id)
        error = str(item.get("error") or "").strip()
        if error:
            line += " · " + error
        return line

    def import_selected(self) -> None:
        service = self._service_or_error()
        if service is None or self._any_busy():
            return
        selected = self._selected_drafts()
        if not selected:
            message = self.t("lofter.importNothingSelected")
            self.app.set_status(message)
            self._drafts_message = message
            self._render_drafts()
            return
        self._busy["import"] = True
        self._import_progress = self.t("lofter.importStarting").format(count=len(selected))
        self._drafts_message = ""
        set_text(self.import_result, "")
        self._render_drafts()
        self.app.set_status(self._import_progress)
        articles = self.runtime.articles

        def on_progress(index: int, total: int, item: dict[str, Any]) -> None:
            self.post(self._on_import_progress, index, total, dict(item))

        def work() -> dict[str, Any]:
            try:
                results = service.import_drafts(
                    selected, article_service=articles, progress=on_progress
                )
                return {"ok": True, "results": results or []}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}

        def done(outcome: dict[str, Any]) -> None:
            self._busy["import"] = False
            if self._closed:
                return
            if not outcome.get("ok"):
                message = self.t("lofter.importFailed").format(error=outcome.get("error") or "")
                self._drafts_message = message
                self._import_progress = ""
                self.app.set_status(message)
                self.refresh_status()
                self._render_drafts()
                self._app_show_error(str(outcome.get("error") or message))
                return
            results = [
                dict(item) for item in (outcome.get("results") or []) if isinstance(item, dict)
            ]
            lines = [self._format_import_result(item) for item in results]
            set_text(
                self.import_result,
                "\n".join(lines) if lines else self.t("lofter.importEmpty"),
            )
            counts = {
                key: sum(1 for item in results if item.get("status") == key)
                for key in ("imported", "updated", "skipped", "failed")
            }
            message = self.t("lofter.importSummary").format(
                total=len(results),
                imported=counts["imported"],
                updated=counts["updated"],
                skipped=counts["skipped"],
                failed=counts["failed"],
            )
            self._import_progress = message
            self._drafts_message = ""
            self.app.set_status(message)
            self.refresh_status()
            self._render_drafts()
            self._after_import()

        self.run_background(work, done, busy=False)

    def _after_import(self) -> None:
        """Refresh the article library (if built) and the publish selector."""
        pages = getattr(self.app, "pages", None)
        refreshed = False
        if pages is not None:
            with contextlib.suppress(Exception):
                if "articles" in pages:
                    page = pages.get("articles")
                    refresh = getattr(page, "refresh_list", None)
                    if callable(refresh):
                        refresh()
                        refreshed = True
        if not refreshed:
            with contextlib.suppress(Exception):
                self.app.after_agent_tool("create_article", True)
        self.refresh_articles()

    # -- publish selectors --------------------------------------------------
    def _render_articles(self) -> None:
        self._sync_buttons()

    def refresh_articles(self) -> None:
        articles: list[dict[str, Any]] = []
        with contextlib.suppress(Exception):
            articles = list(self.runtime.articles_tree("") or [])
        self._articles = articles
        current_label = self.article_combo.get()
        current_id = None
        previous = self._article_choices.get(current_label)
        if previous is not None:
            current_id = previous.get("id")
        choices: dict[str, dict[str, Any]] = {}
        values: list[str] = []
        for article in articles:
            if not isinstance(article, dict) or article.get("id") is None:
                continue
            title = str(article.get("title") or "").strip() or self.t("lofter.untitledArticle")
            label = f"{title}  ·  #{article.get('id')}"
            base_label = label
            suffix = 2
            while label in choices:
                label = f"{base_label} ({suffix})"
                suffix += 1
            choices[label] = article
            values.append(label)
        self._article_choices = choices
        self.article_combo.configure(values=values)
        selected_label = ""
        if current_id is not None:
            for label, article in choices.items():
                if article.get("id") == current_id:
                    selected_label = label
                    break
        if not selected_label and values:
            selected_label = values[0]
        self.article_combo.set(selected_label)
        self._load_chapters(keep_title=bool(current_id is not None and selected_label))
        self._render_articles()

    def _load_chapters(self, *, keep_title: bool) -> None:
        article = self._article_choices.get(self.article_combo.get())
        whole = self.t("lofter.wholeArticle")
        chapter_choices: dict[str, dict[str, Any] | None] = {whole: None}
        values = [whole]
        if article is not None:
            for chapter in article.get("chapters") or []:
                if not isinstance(chapter, dict) or chapter.get("id") is None:
                    continue
                title = str(chapter.get("title") or "").strip() or self.t("lofter.untitledChapter")
                label = f"{title}  ·  #{chapter.get('id')}"
                base_label = label
                suffix = 2
                while label in chapter_choices:
                    label = f"{base_label} ({suffix})"
                    suffix += 1
                chapter_choices[label] = chapter
                values.append(label)
        self._chapter_choices = chapter_choices
        self.chapter_combo.configure(values=values)
        self.chapter_combo.set(values[0])
        if not keep_title:
            self.publish_title_var.set(str((article or {}).get("title") or ""))
        self._sync_buttons()

    def _on_article_selected(self, _event: tk.Event | None = None) -> None:
        self._load_chapters(keep_title=False)

    def _on_chapter_selected(self, _event: tk.Event | None = None) -> None:
        chapter = self._chapter_choices.get(self.chapter_combo.get())
        article = self._article_choices.get(self.article_combo.get())
        if chapter is not None:
            self.publish_title_var.set(str(chapter.get("title") or ""))
        elif article is not None:
            self.publish_title_var.set(str(article.get("title") or ""))

    def _mode(self) -> str:
        return self._mode_choices.get(self.mode_combo.get(), "assist")

    def _mode_text(self, mode: str) -> str:
        for label, value in self._mode_choices.items():
            if value == mode:
                return label
        return mode

    def _append_publish_log(self, line: str) -> None:
        current = get_text(self.publish_log).strip()
        updated = f"{current}\n{line}" if current else line
        set_text(self.publish_log, updated)
        with contextlib.suppress(tk.TclError):
            self.publish_log.see("end")

    def _format_publish_result(self, result: dict[str, Any]) -> str:
        lines: list[str] = []
        ok = bool(result.get("ok"))
        if ok:
            lines.append(
                self.t("lofter.publishSuccess").format(message=str(result.get("message") or ""))
            )
        else:
            lines.append(
                self.t("lofter.publishFailedLine").format(
                    message=str(result.get("error") or result.get("message") or "")
                )
            )
        url = str(result.get("url") or "")
        if url:
            lines.append(self.t("lofter.publishUrl").format(url=url))
        warnings = [str(item) for item in (result.get("warnings") or []) if str(item).strip()]
        if warnings:
            lines.append(self.t("lofter.publishWarnings"))
            lines.extend(f"· {warning}" for warning in warnings)
        lines.append(self.t("lofter.diagnosticsHint").format(path=str(self._diagnostics_dir())))
        return "\n".join(lines)

    def publish(self) -> None:
        service = self._service_or_error()
        if service is None or self._any_busy():
            return
        article = self._article_choices.get(self.article_combo.get())
        if article is None:
            message = self.t("lofter.noArticle")
            self.app.set_status(message)
            messagebox.showwarning(self.t("lofter.publishSection"), message, parent=self)
            return
        chapter = self._chapter_choices.get(self.chapter_combo.get())
        mode = self._mode()
        title = self.publish_title_var.get().strip()
        tags = self.publish_tags_var.get().strip()
        options: dict[str, Any] = {
            "title": title,
            "tags": tags,
            "mode": mode,
            "kind": "text",
        }
        if chapter is not None:
            options["chapter_id"] = chapter.get("id")
        confirm = self.t("lofter.publishConfirm").format(
            title=title or self.t("lofter.untitledPost"),
            mode=self._mode_text(mode),
        )
        if mode == "auto":
            confirm += "\n\n" + self.t("lofter.publishConfirmAuto")
        if not messagebox.askyesno(self.t("lofter.publishConfirmTitle"), confirm, parent=self):
            return
        self._busy["publish"] = True
        self._action_message = self.t("lofter.publishRunning")
        set_text(self.publish_log, self.t("lofter.publishRunning"))
        self._render_status()
        self.app.set_status(self.t("lofter.publishRunning"))
        article_id = article.get("id")

        def work() -> dict[str, Any]:
            try:
                return {
                    "ok": True,
                    "result": service.publish_article(article_id, options) or {},
                }
            except Exception as exc:
                return {"ok": False, "error": str(exc)}

        def done(outcome: dict[str, Any]) -> None:
            self._busy["publish"] = False
            if self._closed:
                return
            if outcome.get("ok"):
                result = dict(outcome.get("result") or {})
                text = self._format_publish_result(result)
                set_text(self.publish_log, text)
                ok = bool(result.get("ok"))
                if ok:
                    status_text = str(result.get("message") or self.t("lofter.publishDone"))
                else:
                    status_text = str(
                        result.get("error")
                        or result.get("message")
                        or self.t("lofter.publishFailedPlain")
                    )
                self._action_message = status_text
                self.app.set_status(status_text)
                self.refresh_status()
                if not ok:
                    self._app_show_error(status_text)
            else:
                message = self.t("lofter.publishFailedLine").format(
                    message=str(outcome.get("error") or "")
                )
                set_text(self.publish_log, message)
                self._action_message = message
                self.refresh_status()
                self.app.set_status(message)
                self._app_show_error(str(outcome.get("error") or message))

        self.run_background(work, done, busy=False)

    # -- footer helpers -----------------------------------------------------
    def _open_dir(self, path: Path) -> None:
        with contextlib.suppress(OSError):
            path.mkdir(parents=True, exist_ok=True)
        try:
            if os.name == "nt":
                os.startfile(str(path))  # type: ignore[attr-defined]
            else:
                webbrowser.open(path.as_uri())
        except Exception:
            self.app.set_status(self.t("lofter.openDirFailed").format(path=str(path)))

    def open_diagnostics_dir(self) -> None:
        self._open_dir(self._diagnostics_dir())

    def open_profile_dir(self) -> None:
        self._open_dir(self._profile_dir())
