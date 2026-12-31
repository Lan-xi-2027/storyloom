"""Native streaming writing workspace with cooperative cancellation."""

from __future__ import annotations

import asyncio
import threading
import tkinter as tk
from tkinter import simpledialog, ttk
from typing import Any

from .widgets import Page, get_text, labeled_text, set_text


class WritingPage(Page):
    def _build(self) -> None:
        self.article: dict[str, Any] | None = None
        self.cancel_event = threading.Event()
        self.generating = False
        self.heading(self.t("nav.writing"), self.t("writing.subtitle"))
        controls = ttk.Frame(self)
        controls.pack(fill="x", pady=(0, 12))
        self.mode = tk.StringVar(value="continue")
        ttk.Radiobutton(
            controls, text=self.t("writing.continue"), value="continue", variable=self.mode
        ).pack(side="left")
        ttk.Radiobutton(
            controls, text=self.t("writing.rewrite"), value="rewrite", variable=self.mode
        ).pack(side="left", padx=12)
        self.generate_button = ttk.Button(
            controls, text=self.t("writing.generate"), style="Accent.TButton", command=self.generate
        )
        self.generate_button.pack(side="right")
        self.stop_button = ttk.Button(controls, text=self.t("writing.stop"), command=self.stop)
        self.stop_button.pack(side="right", padx=(0, 8))
        self.stop_button.state(["disabled"])
        panes = ttk.Panedwindow(self, orient="vertical")
        panes.pack(fill="both", expand=True)
        source_frame, self.source = labeled_text(panes, self.t("writing.source"), height=12)
        output_frame, self.output = labeled_text(panes, self.t("writing.output"), height=12)
        panes.add(source_frame, weight=1)
        panes.add(output_frame, weight=1)
        instruction_frame, self.instruction = labeled_text(
            self, self.t("writing.instruction"), height=3
        )
        instruction_frame.pack(fill="x", pady=(12, 8))
        actions = ttk.Frame(self)
        actions.pack(fill="x")
        ttk.Button(actions, text=self.t("writing.replace"), command=self.replace).pack(side="left")
        ttk.Button(actions, text=self.t("writing.append"), command=self.append).pack(
            side="left", padx=6
        )
        ttk.Button(actions, text=self.t("writing.saveArticle"), command=self.save_article).pack(
            side="right"
        )

    def set_source(self, content: str, article: dict[str, Any] | None = None) -> None:
        set_text(self.source, content)
        self.article = article

    def generate(self) -> None:
        if self.generating:
            return
        source = get_text(self.source).strip()
        if not source:
            self.app.show_error(self.t("writing.empty"))
            return
        self.cancel_event.clear()
        self.generating = True
        set_text(self.output, "")
        self.generate_button.state(["disabled"])
        self.stop_button.state(["!disabled"])
        self.app.set_status(self.t("common.working"))

        async def collect() -> None:
            async for token in self.runtime.write(
                self.mode.get(), source, get_text(self.instruction)
            ):
                if self.cancel_event.is_set():
                    break
                self._events.put((self._append_token, (token,)))
                await asyncio.sleep(0)

        def work() -> None:
            asyncio.run(collect())

        def done(_result: Any) -> None:
            self.generating = False
            self.generate_button.state(["!disabled"])
            self.stop_button.state(["disabled"])
            self.app.set_status(
                self.t("writing.cancelled")
                if self.cancel_event.is_set()
                else self.t("writing.done")
            )

        self.run_background(work, done, busy=False)

    def _append_token(self, token: str) -> None:
        self.output.insert("end", token)
        self.output.see("end")

    def stop(self) -> None:
        self.cancel_event.set()
        self.stop_button.state(["disabled"])

    def replace(self) -> None:
        set_text(self.source, get_text(self.output))

    def append(self) -> None:
        source = get_text(self.source).rstrip()
        output = get_text(self.output).strip()
        set_text(self.source, f"{source}\n\n{output}".strip())

    def save_article(self) -> None:
        title = simpledialog.askstring(
            self.t("writing.saveArticle"), self.t("common.title"), parent=self
        )
        if not title or not title.strip():
            return
        article = self.runtime.articles.create(title.strip(), get_text(self.source))
        self.article = article
        self.app.pages["articles"].refresh_list(article["id"])
        self.app.set_status(self.t("library.saved"))

    def close(self) -> None:
        self.cancel_event.set()
        super().close()
