"""Native "Mobile sync" page: start/stop the LAN server and show URLs + QR code.

The server binds only after the user clicks "开启手机同步".  The QR code encodes
the first LAN URL including the pairing token; ``qrcode`` and Pillow are optional
desktop dependencies — when they are missing the page shows a readable hint and
the URL / token can still be copied manually.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any

from .widgets import COLORS, Card, Page, ScrollableFrame, section_title

try:  # pragma: no cover - optional desktop extras
    import qrcode
except ImportError:  # pragma: no cover
    qrcode = None

try:  # pragma: no cover - optional desktop extras
    from PIL import Image, ImageTk
except ImportError:  # pragma: no cover
    Image = None
    ImageTk = None

QR_SIZE = 220
_HELP_KEYS = (
    "mobile.helpWifi",
    "mobile.helpFirewall",
    "mobile.helpAp",
    "mobile.helpSecurity",
    "mobile.helpNoImages",
)


class MobileSyncPage(Page):
    """Desktop control panel for the optional LAN phone companion."""

    def _build(self) -> None:
        self.heading(self.t("nav.mobile"), self.t("mobile.subtitle"))
        self._status: dict[str, Any] = {}
        self._busy = False
        self._code_visible = False
        self._qr_photo: Any = None
        self._qr_rendered_url = ""
        self.scroll = ScrollableFrame(self)
        self.scroll.pack(fill="both", expand=True)
        self.form = self.scroll.inner
        self.form.columnconfigure(0, weight=1)
        self._build_status_card()
        self._build_address_card()
        self._build_help_card()
        self._apply_status(self._service_status())

    # -- helpers -------------------------------------------------------------------
    def _service(self) -> Any:
        return getattr(self.runtime, "mobile_sync", None)

    def _service_status(self) -> dict[str, Any]:
        service = self._service()
        if service is None:
            return {
                "running": False,
                "urls": [],
                "lan_ips": [],
                "token": "",
                "error": self.t("mobile.unavailable"),
            }
        try:
            return dict(service.status())
        except Exception as exc:  # pragma: no cover - defensive
            return {"running": False, "urls": [], "lan_ips": [], "token": "", "error": str(exc)}

    # -- construction ----------------------------------------------------------------
    def _build_status_card(self) -> None:
        card = Card(self.form, padding=18)
        card.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        body = card.body
        header = tk.Frame(body, background=COLORS["surface"])
        header.pack(fill="x", pady=(0, 6))
        section_title(header, self.t("mobile.statusTitle")).pack(side="left")
        self.status_dot = tk.Label(
            header,
            text="●",
            background=COLORS["surface"],
            foreground=COLORS["subtle"],
            font=("Microsoft YaHei UI", 11),
        )
        self.status_dot.pack(side="right")
        self.status_label = ttk.Label(
            header, text=self.t("mobile.stopped"), style="CardTitle.TLabel"
        )
        self.status_label.pack(side="right", padx=(0, 6))
        ttk.Label(
            body,
            text=self.t("mobile.statusHint"),
            style="CardMuted.TLabel",
            wraplength=900,
            justify="left",
        ).pack(anchor="w", pady=(0, 10))
        buttons = tk.Frame(body, background=COLORS["surface"])
        buttons.pack(fill="x")
        self.toggle_btn = ttk.Button(
            buttons, text=self.t("mobile.start"), style="Accent.TButton", command=self._toggle
        )
        self.toggle_btn.pack(side="left")
        ttk.Button(buttons, text=self.t("mobile.refresh"), command=self.refresh_status).pack(
            side="left", padx=(8, 0)
        )
        self.error_label = ttk.Label(
            body, text="", style="Warn.TLabel", wraplength=900, justify="left"
        )
        self.error_label.pack(anchor="w", pady=(8, 0))
        self.clients_label = ttk.Label(body, text="", style="CardMuted.TLabel")
        self.clients_label.pack(anchor="w", pady=(4, 0))

    def _build_address_card(self) -> None:
        card = Card(self.form, padding=18)
        card.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        body = card.body
        section_title(body, self.t("mobile.addressesTitle")).pack(anchor="w", pady=(0, 6))
        self.urls_frame = tk.Frame(body, background=COLORS["surface"])
        self.urls_frame.pack(fill="x")
        self.urls_hint = ttk.Label(
            body, text="", style="CardMuted.TLabel", wraplength=900, justify="left"
        )
        self.urls_hint.pack(anchor="w", pady=(4, 0))

        section_title(body, self.t("mobile.tokenTitle")).pack(anchor="w", pady=(12, 4))
        token_row = tk.Frame(body, background=COLORS["surface"])
        token_row.pack(fill="x")
        self.token_entry = ttk.Entry(token_row)
        self.token_entry.configure(state="readonly")
        self.token_entry.pack(side="left", fill="x", expand=True)
        self.token_toggle = ttk.Button(
            token_row,
            text=self.t("mobile.show"),
            style="Ghost.TButton",
            command=self._toggle_token,
        )
        self.token_toggle.pack(side="left", padx=(6, 0))
        ttk.Button(token_row, text=self.t("mobile.copy"), command=self._copy_token).pack(
            side="left", padx=(6, 0)
        )
        ttk.Button(token_row, text=self.t("mobile.regenerate"), command=self._regenerate).pack(
            side="left", padx=(6, 0)
        )
        ttk.Label(
            body,
            text=self.t("mobile.tokenHint"),
            style="CardMuted.TLabel",
            wraplength=900,
            justify="left",
        ).pack(anchor="w", pady=(6, 0))

        self.qr_holder = tk.Frame(body, background=COLORS["surface"])
        self.qr_holder.pack(anchor="w", pady=(10, 0))
        self.qr_label = tk.Label(self.qr_holder, background=COLORS["surface"])
        self.qr_label.pack(side="left")
        self.qr_hint = ttk.Label(
            self.qr_holder, text="", style="CardMuted.TLabel", wraplength=600, justify="left"
        )
        self.qr_hint.pack(side="left", padx=(10, 0))

    def _build_help_card(self) -> None:
        card = Card(self.form, padding=18)
        card.grid(row=2, column=0, sticky="ew")
        body = card.body
        section_title(body, self.t("mobile.helpTitle")).pack(anchor="w", pady=(0, 8))
        for key in _HELP_KEYS:
            ttk.Label(
                body,
                text="• " + self.t(key),
                style="CardMuted.TLabel",
                wraplength=900,
                justify="left",
            ).pack(anchor="w", pady=2)

    # -- rendering ---------------------------------------------------------------------
    def _apply_status(self, status: dict[str, Any]) -> None:
        self._status = dict(status or {})
        running = bool(self._status.get("running"))
        self.status_dot.configure(foreground=COLORS["success"] if running else COLORS["subtle"])
        self.status_label.configure(
            text=self.t("mobile.running") if running else self.t("mobile.stopped")
        )
        self.toggle_btn.configure(text=self.t("mobile.stop") if running else self.t("mobile.start"))
        self.error_label.configure(text=str(self._status.get("error") or ""))
        for child in list(self.urls_frame.winfo_children()):
            child.destroy()
        urls = [str(url) for url in (self._status.get("urls") or [])]
        if urls:
            for url in urls:
                row = tk.Frame(self.urls_frame, background=COLORS["surface"])
                row.pack(fill="x", pady=2)
                ttk.Label(
                    row, text=url, style="CardLabel.TLabel", wraplength=560, justify="left"
                ).pack(side="left", fill="x", expand=True)
                ttk.Button(
                    row,
                    text=self.t("mobile.copy"),
                    command=lambda value=url: self._copy(value),
                ).pack(side="right", padx=(6, 0))
            self.urls_hint.configure(text="")
        elif running:
            self.urls_hint.configure(text=self.t("mobile.noLan"))
        else:
            self.urls_hint.configure(text=self.t("mobile.addressesHint"))
        self._paint_token(str(self._status.get("token") or ""))
        clients = self._status.get("clients") or 0
        last_seen = self._status.get("last_seen") or ""
        if running:
            text = self.t("mobile.clients").format(count=clients)
            if last_seen:
                text += " · " + self.t("mobile.lastSeen").format(time=last_seen)
            self.clients_label.configure(text=text)
        else:
            self.clients_label.configure(text="")
        self._paint_qr(urls[0] if (running and urls) else "")

    def _paint_token(self, token: str) -> None:
        if not token:
            display = ""
        elif self._code_visible:
            display = token
        elif len(token) > 10:
            display = f"{token[:4]}…{token[-4:]}"
        else:
            display = "…"
        self.token_entry.configure(state="normal")
        self.token_entry.delete(0, "end")
        self.token_entry.insert(0, display)
        self.token_entry.configure(state="readonly")
        self.token_toggle.configure(
            text=self.t("mobile.hide") if self._code_visible else self.t("mobile.show")
        )

    def _paint_qr(self, url: str) -> None:
        if url == self._qr_rendered_url:
            return
        self._qr_rendered_url = url
        self._qr_photo = None
        self.qr_label.configure(image="")
        if not url:
            self.qr_hint.configure(text=self.t("mobile.qrHint") if self._service() else "")
            return
        photo = self._make_qr(url)
        if photo is None:
            self.qr_hint.configure(text=self.t("mobile.qrUnavailable"))
            return
        self._qr_photo = photo
        self.qr_label.configure(image=photo)
        self.qr_hint.configure(text=self.t("mobile.qrHint"))

    def _make_qr(self, url: str) -> Any:
        if qrcode is None or Image is None or ImageTk is None:
            return None
        try:
            code = qrcode.QRCode(
                error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=8, border=2
            )
            code.add_data(url)
            code.make(fit=True)
            made = code.make_image(fill_color="#181b35", back_color="#ffffff")
            image = made.get_image() if hasattr(made, "get_image") else made
            if hasattr(image, "convert"):
                image = image.convert("RGB")
            if hasattr(image, "resize"):
                resampling = getattr(Image, "Resampling", Image).NEAREST
                image = image.resize((QR_SIZE, QR_SIZE), resampling)
            return ImageTk.PhotoImage(image, master=self)
        except Exception:  # pragma: no cover - image rendering is best-effort
            return None

    # -- actions -------------------------------------------------------------------------
    def refresh_status(self) -> None:
        self._apply_status(self._service_status())

    def on_show(self) -> None:
        self.refresh_status()

    def _toggle(self) -> None:
        if self._busy:
            return
        service = self._service()
        if service is None:
            self.error_label.configure(text=self.t("mobile.unavailable"))
            return
        running = bool(self._status.get("running"))
        self._busy = True
        self.toggle_btn.configure(state="disabled")
        self.app.set_status(self.t("mobile.starting"))

        def work() -> dict[str, Any]:
            try:
                result = service.stop() if running else service.start()
                status = service.status() if isinstance(result, bool) else result
                return {"ok": True, "status": status}
            except Exception as exc:
                try:
                    status = service.status()
                except Exception:  # pragma: no cover - defensive
                    status = {}
                return {"ok": False, "error": str(exc), "status": status}

        def done(result: dict[str, Any]) -> None:
            self._busy = False
            self.toggle_btn.configure(state="normal")
            status = result.get("status") or self._service_status()
            self._apply_status(status)
            if not result.get("ok"):
                self.error_label.configure(
                    text=str(result.get("error") or self.t("mobile.startFailed"))
                )
                self.app.set_status(self.t("mobile.startFailed"))
            else:
                self.app.set_status(
                    self.t("mobile.running") if status.get("running") else self.t("mobile.stopped")
                )

        self.run_background(work, done)

    def _copy(self, value: str) -> None:
        if not value:
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(value)
            self.update_idletasks()
        except tk.TclError:  # pragma: no cover - clipboard unavailable
            pass
        self.app.set_status(self.t("mobile.copied"))

    def _copy_token(self) -> None:
        self._copy(str(self._status.get("token") or ""))

    def _toggle_token(self) -> None:
        self._code_visible = not self._code_visible
        self._paint_token(str(self._status.get("token") or ""))

    def _regenerate(self) -> None:
        if self._busy:
            return
        service = self._service()
        if service is None:
            self.error_label.configure(text=self.t("mobile.unavailable"))
            return
        if not messagebox.askyesno(
            self.t("mobile.regenerate"),
            self.t("mobile.regenerateConfirm"),
            parent=self,
        ):
            return
        self._busy = True
        self.toggle_btn.configure(state="disabled")

        def work() -> dict[str, Any]:
            try:
                return {"ok": True, "status": service.regenerate_token()}
            except Exception as exc:
                try:
                    status = service.status()
                except Exception:  # pragma: no cover - defensive
                    status = {}
                return {"ok": False, "error": str(exc), "status": status}

        def done(result: dict[str, Any]) -> None:
            self._busy = False
            self.toggle_btn.configure(state="normal")
            self._apply_status(result.get("status") or self._service_status())
            if result.get("ok"):
                self.app.set_status(self.t("mobile.regenerateDone"))
            else:
                self.error_label.configure(text=str(result.get("error") or ""))

        self.run_background(work, done)
