"""Native AI assistant workspace with tool-call cards and streaming output."""

from __future__ import annotations

import asyncio
import contextlib
import json
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any

from .widgets import (
    COLORS,
    FONT_FAMILY,
    Card,
    Page,
    get_text,
    section_title,
    set_text,
    text_widget,
)

SUMMARY_LIMIT = 280
DELTA_FLUSH_MS = 50


def _truncate(value: Any, limit: int = SUMMARY_LIMIT) -> str:
    text = str(value)
    collapsed = " ".join(text.split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[: limit - 1] + "…"


def _json_summary(value: Any) -> str:
    if value in (None, "", {}, []):
        return ""
    try:
        rendered = json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        rendered = str(value)
    return _truncate(rendered)


def _args_summary(arguments: Any) -> str:
    """Compact key=value rendering of tool arguments for the transcript card."""
    if arguments in (None, "", {}, []):
        return ""
    if isinstance(arguments, dict):
        parts: list[str] = []
        for key, value in arguments.items():
            if isinstance(value, str):
                collapsed = " ".join(value.split())
                rendered = _truncate(collapsed, 120)
                if not rendered or " " in rendered or any(ch in rendered for ch in ",;={}[]"):
                    rendered = f'"{rendered}"'
                parts.append(f"{key}={rendered}")
            else:
                try:
                    rendered = json.dumps(value, ensure_ascii=False)
                except (TypeError, ValueError):
                    rendered = str(value)
                parts.append(f"{key}={_truncate(rendered, 120)}")
        return _truncate(" · ".join(parts), SUMMARY_LIMIT)
    return _json_summary(arguments)


class AgentPage(Page):
    def _build(self) -> None:
        self.sessions: list[dict[str, Any]] = []
        self.articles: list[dict[str, Any]] = []
        self.current_session_id: int | None = None
        self.generating = False
        self.cancel_event = threading.Event()
        self._has_messages = False
        self._assistant_started = False
        self._delta_chunks: list[str] = []
        self._delta_after_id: str | None = None
        self.heading(self.t("agent.title"), self.t("agent.subtitle"))

        body = tk.Frame(self, background=COLORS["background"])
        body.pack(fill="both", expand=True)

        sidebar = tk.Frame(body, background=COLORS["background"], width=250)
        sidebar.pack(side="left", fill="y", padx=(0, 14))
        sidebar.pack_propagate(False)

        sessions_card = Card(sidebar, padding=12)
        sessions_card.pack(fill="both", expand=True)
        section_title(sessions_card.body, self.t("agent.sessions")).pack(anchor="w", pady=(0, 10))
        self.new_button = ttk.Button(
            sessions_card.body,
            text=self.t("agent.newChat"),
            style="Accent.TButton",
            command=self.new_session,
        )
        self.new_button.pack(fill="x", pady=(0, 10))
        self.delete_button = ttk.Button(
            sessions_card.body,
            text=self.t("agent.deleteSession"),
            style="Danger.TButton",
            command=self.delete_session,
        )
        self.delete_button.pack(side="bottom", fill="x", pady=(10, 0))
        list_frame = tk.Frame(sessions_card.body, background=COLORS["surface"])
        list_frame.pack(fill="both", expand=True)
        session_scroll = ttk.Scrollbar(list_frame, orient="vertical")
        self.session_list = tk.Listbox(
            list_frame,
            selectmode="browse",
            exportselection=False,
            activestyle="none",
            height=12,
            relief="flat",
            borderwidth=0,
            highlightthickness=1,
            highlightbackground=COLORS["line"],
            highlightcolor=COLORS["accent"],
            background=COLORS["surface"],
            foreground=COLORS["ink"],
            selectbackground=COLORS["selection"],
            selectforeground=COLORS["ink"],
            font=(FONT_FAMILY, 10),
            yscrollcommand=session_scroll.set,
        )
        session_scroll.configure(command=self.session_list.yview)
        session_scroll.pack(side="right", fill="y")
        self.session_list.pack(side="left", fill="both", expand=True)
        self.session_list.bind("<<ListboxSelect>>", self._on_session_select)

        chat = tk.Frame(body, background=COLORS["background"])
        chat.pack(side="left", fill="both", expand=True)

        toolbar_card = Card(chat, padding=10)
        toolbar_card.pack(fill="x", pady=(0, 10))
        toolbar = toolbar_card.body
        ttk.Label(toolbar, text=self.t("agent.article"), style="CardLabel.TLabel").pack(
            side="left", padx=(0, 8)
        )
        self.article_picker = ttk.Combobox(
            toolbar,
            state="readonly",
            values=(self.t("agent.noArticle"),),
            width=30,
        )
        self.article_picker.pack(side="left", fill="x", expand=True)
        self.article_picker.current(0)

        composer_card = Card(chat, padding=12)
        composer_card.pack(side="bottom", fill="x")
        composer = composer_card.body
        ttk.Label(composer, text=self.t("agent.placeholder"), style="CardMuted.TLabel").pack(
            anchor="w", pady=(0, 4)
        )
        self.input_box = text_widget(composer, height=3)
        self.input_box.pack(fill="x")
        buttons = tk.Frame(composer, background=COLORS["surface"])
        buttons.pack(fill="x", pady=(8, 0))
        self.send_button = ttk.Button(
            buttons, text=self.t("agent.send"), style="Accent.TButton", command=self.send
        )
        self.send_button.pack(side="right")
        self.stop_button = ttk.Button(buttons, text=self.t("agent.stop"), command=self.stop)
        self.stop_button.pack(side="right", padx=(0, 8))
        self.stop_button.state(["disabled"])

        messages_card = Card(chat, padding=12)
        messages_card.pack(fill="both", expand=True, pady=(0, 10))
        transcript_frame = tk.Frame(messages_card.body, background=COLORS["surface"])
        transcript_frame.pack(fill="both", expand=True)
        transcript_scroll = ttk.Scrollbar(transcript_frame, orient="vertical")
        self.transcript = text_widget(transcript_frame, height=12)
        self.transcript.configure(
            yscrollcommand=transcript_scroll.set, background=COLORS["surface_alt"]
        )
        transcript_scroll.configure(command=self.transcript.yview)
        transcript_scroll.pack(side="right", fill="y")
        self.transcript.pack(side="left", fill="both", expand=True)
        self.transcript.tag_configure(
            "label-user",
            foreground=COLORS["accent_ink"],
            font=(FONT_FAMILY, 10, "bold"),
            spacing1=12,
            spacing3=2,
        )
        self.transcript.tag_configure(
            "label-assistant",
            foreground=COLORS["muted"],
            font=(FONT_FAMILY, 10, "bold"),
            spacing1=12,
            spacing3=2,
        )
        self.transcript.tag_configure(
            "body",
            foreground=COLORS["ink"],
            spacing3=4,
        )
        self.transcript.tag_configure(
            "tool",
            foreground=COLORS["muted"],
            font=(FONT_FAMILY, 9),
            spacing1=2,
        )
        self.transcript.tag_configure(
            "error",
            foreground=COLORS["danger"],
            font=(FONT_FAMILY, 9),
            spacing1=2,
        )
        self.transcript.tag_configure(
            "muted",
            foreground=COLORS["subtle"],
            font=(FONT_FAMILY, 9),
            spacing1=6,
        )
        for index in (1, 2, 3):
            self.transcript.tag_configure(
                f"suggest-{index}",
                foreground=COLORS["accent"],
                font=(FONT_FAMILY, 10, "bold"),
                spacing1=6,
            )
        self.transcript.configure(state="disabled")

        self._show_empty_state()

    def _append(self, text: str, tag: str | None = None) -> None:
        if not text:
            return
        self.transcript.configure(state="normal")
        if tag is None:
            self.transcript.insert("end", text)
        else:
            self.transcript.insert("end", text, tag)
        self.transcript.configure(state="disabled")
        self.transcript.see("end")

    def _clear_transcript(self) -> None:
        self._reset_deltas()
        self.transcript.configure(state="normal")
        self.transcript.delete("1.0", "end")
        self.transcript.configure(state="disabled")
        self._has_messages = False

    def _reset_deltas(self) -> None:
        if self._delta_after_id is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(self._delta_after_id)
            self._delta_after_id = None
        self._delta_chunks.clear()

    def _append_delta(self, text: str) -> None:
        """Buffer streamed text and flush it in one insert (keeps Tk responsive)."""
        if not text:
            return
        if not self._assistant_started:
            self._append(f"{self.t('agent.assistant')}\n", "label-assistant")
            self._assistant_started = True
        self._has_messages = True
        self._delta_chunks.append(text)
        if self._delta_after_id is None:
            self._delta_after_id = self.after(DELTA_FLUSH_MS, self._flush_deltas)

    def _flush_deltas(self) -> None:
        self._delta_after_id = None
        if self._closed or not self._delta_chunks:
            self._delta_chunks.clear()
            return
        text = "".join(self._delta_chunks)
        self._delta_chunks.clear()
        self._append(text, "body")

    def _flush_deltas_now(self) -> None:
        if self._delta_after_id is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(self._delta_after_id)
            self._delta_after_id = None
        self._flush_deltas()

    def _show_empty_state(self) -> None:
        self._clear_transcript()
        self._assistant_started = False
        self._append(f"{self.t('agent.empty')}\n", "muted")
        self._append(f"{self.t('agent.emptyHint')}\n", "muted")
        for index in (1, 2, 3):
            key = f"agent.suggest{index}"
            text = self.t(key)
            tag = f"suggest-{index}"
            self._append(f"✦ {text}\n", tag)
            self.transcript.tag_bind(
                tag, "<Button-1>", lambda _e, value=text: self._use_suggestion(value)
            )

    def _use_suggestion(self, text: str) -> None:
        set_text(self.input_box, text)
        self.input_box.focus_set()

    def _append_user(self, content: str) -> None:
        self._append(f"{self.t('agent.you')}\n", "label-user")
        self._append(f"{content}\n", "body")
        self._has_messages = True

    def _append_assistant(self, content: str) -> None:
        self._append(f"{self.t('agent.assistant')}\n", "label-assistant")
        self._append(f"{content}\n", "body")
        self._has_messages = True

    def _append_tool_call(self, name: str, arguments: Any) -> None:
        self._append(f"▸ {self.t('agent.toolCall').format(name=name)}\n", "tool")
        summary = _args_summary(arguments)
        if summary:
            self._append(f"  {self.t('agent.toolArgs')}: {summary}\n", "tool")
        self._assistant_started = False

    def _result_summary(self, ok: bool, result: Any) -> str:
        if isinstance(result, dict):
            if not ok:
                error = result.get("error")
                if error:
                    return _truncate(error)
            images = result.get("images")
            if isinstance(images, list) and images:
                return self.t("agent.imagesGenerated").format(count=len(images))
            relationship = result.get("relationship")
            if isinstance(relationship, dict):
                edge = (
                    f"{relationship.get('source_name', '')} → "
                    f"{relationship.get('target_name', '')} · {relationship.get('label', '')}"
                ).strip(" ·→")
                prefix = f"#{relationship.get('id', '?')} "
                return _truncate(prefix + edge)
            for key in ("character", "article", "chapter"):
                payload = result.get(key)
                if isinstance(payload, dict):
                    title = payload.get("title") or payload.get("name", "")
                    return _truncate(f"#{payload.get('id', '?')} {title}")
        if not ok and isinstance(result, str):
            return _truncate(result)
        return _json_summary(result)

    def _append_tool_result(self, name: str, ok: bool, result: Any) -> None:
        label = self.t("agent.toolDone") if ok else self.t("agent.toolFailed")
        marker = "✓" if ok else "✗"
        line = f"{marker} {label}"
        if name:
            line += f" · {name}"
        summary = self._result_summary(ok, result)
        if summary:
            line += f": {summary}"
        self._append(f"{line}\n", "tool" if ok else "error")
        self._has_messages = True
        self._assistant_started = False

    def _render_history(self, messages: list[dict[str, Any]]) -> None:
        self._clear_transcript()
        self._assistant_started = False
        for message in messages:
            if not isinstance(message, dict):
                continue
            role = message.get("role")
            content = str(message.get("content") or "")
            if role == "user":
                if content:
                    self._append_user(content)
            elif role == "assistant":
                if content:
                    self._append_assistant(content)
                calls = message.get("tool_calls")
                if isinstance(calls, list):
                    for call in calls:
                        if isinstance(call, dict):
                            self._append_tool_call(
                                str(call.get("name") or ""), call.get("arguments")
                            )
            elif role == "tool":
                self._append_tool_result(
                    str(message.get("tool_name") or ""),
                    bool(message.get("tool_ok", True)),
                    message.get("tool_result"),
                )
        if not self._has_messages:
            self._show_empty_state()

    def _handle_event(self, event: Any) -> None:
        if not isinstance(event, dict):
            return
        kind = event.get("type")
        if kind == "delta":
            self._append_delta(str(event.get("text") or ""))
            return
        self._flush_deltas_now()
        if kind == "tool_call":
            self._append_tool_call(str(event.get("name") or ""), event.get("arguments"))
        elif kind == "tool_result":
            name = str(event.get("name") or "")
            ok = bool(event.get("ok", True))
            self._append_tool_result(name, ok, event.get("result"))
            self._notify_tool_change(name, ok, event.get("changed"))
        elif kind == "error":
            message = str(event.get("message") or "").strip()
            self._append(f"{self.t('agent.error')}: {message}\n", "error")
            self._assistant_started = False
        elif kind == "cancelled":
            self._append(f"{self.t('agent.cancelled')}\n", "muted")
            self._assistant_started = False

    def _notify_tool_change(self, name: str, ok: bool, changed: Any = None) -> None:
        """Refresh data the tool just changed and let the app sync affected pages."""
        if changed == "articles":
            self.refresh_articles()
        callback = getattr(self.app, "after_agent_tool", None)
        if callback is None:
            return
        with contextlib.suppress(Exception):
            callback(name, ok)

    def _article_id(self) -> int | None:
        index = self.article_picker.current()
        if index <= 0 or index - 1 >= len(self.articles):
            return None
        return int(self.articles[index - 1]["id"])

    def refresh_articles(self) -> None:
        previous = self._article_id()
        self.articles = [dict(article) for article in self.runtime.articles.list()]
        values = [self.t("agent.noArticle")]
        for article in self.articles:
            values.append(str(article.get("title") or self.t("agent.untitled")))
        self.article_picker.configure(values=values)
        index = 0
        if previous is not None:
            for position, article in enumerate(self.articles, start=1):
                if int(article["id"]) == previous:
                    index = position
                    break
        self.article_picker.current(index)

    def _select_article(self, article_id: Any) -> None:
        index = 0
        if article_id is not None:
            for position, article in enumerate(self.articles, start=1):
                if int(article["id"]) == int(article_id):
                    index = position
                    break
        self.article_picker.current(index)

    def refresh_sessions(self) -> None:
        keep = self.current_session_id
        self.sessions = [dict(item) for item in self.runtime.agent_sessions()]
        self.session_list.delete(0, "end")
        for session in self.sessions:
            title = str(session.get("title") or "").strip() or self.t("agent.untitled")
            self.session_list.insert("end", title)
        ids = {int(session["id"]) for session in self.sessions}
        if keep is not None and int(keep) in ids:
            self._select_session_row(keep)
        else:
            self.current_session_id = None
            self.session_list.selection_clear(0, "end")

    def _select_session_row(self, session_id: int) -> None:
        for index, session in enumerate(self.sessions):
            if int(session["id"]) == int(session_id):
                self.session_list.selection_clear(0, "end")
                self.session_list.selection_set(index)
                self.session_list.see(index)
                return

    def _on_session_select(self, _event: Any = None) -> None:
        selection = self.session_list.curselection()
        if not selection:
            return
        index = selection[0]
        if index >= len(self.sessions):
            return
        session_id = int(self.sessions[index]["id"])
        if session_id == self.current_session_id:
            return
        self.open_session(session_id)

    def open_session(self, session_id: int) -> None:
        if self.generating:
            return
        session = self.runtime.agent_session(session_id)
        if session is None:
            self.refresh_sessions()
            return
        if not self.articles:
            self.refresh_articles()
        self.current_session_id = int(session.get("id", session_id))
        self._render_history(list(session.get("messages") or []))
        self._select_article(session.get("article_id"))
        self._select_session_row(self.current_session_id)

    def new_session(self) -> None:
        if self.generating:
            return
        self.current_session_id = None
        self.session_list.selection_clear(0, "end")
        self._show_empty_state()
        self.input_box.focus_set()

    def delete_session(self) -> None:
        if self.generating:
            return
        session_id = self.current_session_id
        if session_id is None:
            selection = self.session_list.curselection()
            if selection and selection[0] < len(self.sessions):
                session_id = int(self.sessions[selection[0]]["id"])
        if session_id is None:
            return
        session = next((item for item in self.sessions if int(item["id"]) == int(session_id)), None)
        title = str((session or {}).get("title") or "").strip() or self.t("agent.untitled")
        if not messagebox.askyesno(
            self.t("agent.deleteSession"),
            f"{self.t('agent.deleteConfirm')}\n\n{title}",
            parent=self,
        ):
            return
        removed = self.runtime.delete_agent_session(session_id)
        if removed and self.current_session_id == session_id:
            self.current_session_id = None
            self._show_empty_state()
        self.refresh_sessions()

    def _finish(self) -> None:
        self._flush_deltas_now()
        self.generating = False
        self.send_button.state(["!disabled"])
        self.stop_button.state(["disabled"])
        self.refresh_sessions()
        self.app.set_status(
            self.t("agent.cancelled") if self.cancel_event.is_set() else self.t("agent.done")
        )

    def send(self) -> None:
        if self.generating:
            return
        text = get_text(self.input_box).strip()
        if not text:
            self.app.show_error(self.t("agent.emptyInput"))
            return
        article_id = self._article_id()
        if self.current_session_id is None:
            try:
                session = self.runtime.create_agent_session(title=text[:40], article_id=article_id)
            except Exception as exc:  # pragma: no cover - defensive UI guard
                self.app.show_error(str(exc))
                return
            self.current_session_id = int(session["id"])
            self.refresh_sessions()
            self._select_session_row(self.current_session_id)
        session_id = int(self.current_session_id)
        set_text(self.input_box, "")
        self.cancel_event.clear()
        self.generating = True
        self.send_button.state(["disabled"])
        self.stop_button.state(["!disabled"])
        self.app.set_status(self.t("common.working"))
        if not self._has_messages:
            self._clear_transcript()
        self._reset_deltas()
        self._assistant_started = False
        self._append_user(text)

        async def collect() -> None:
            async for event in self.runtime.agent_reply(
                session_id,
                text,
                article_id,
                should_cancel=self.cancel_event.is_set,
            ):
                if self.cancel_event.is_set():
                    break
                self._events.put((self._handle_event, (event,)))
                await asyncio.sleep(0)

        def work() -> None:
            try:
                asyncio.run(collect())
            except Exception:
                # run_background reports the error; reset the page state as well.
                self._events.put((self._finish, ()))
                raise

        def done(_result: Any) -> None:
            self._finish()

        self.run_background(work, done, busy=False)

    def stop(self) -> None:
        self.cancel_event.set()
        self.stop_button.state(["disabled"])

    def on_show(self) -> None:
        self.refresh_articles()
        self.refresh_sessions()

    def close(self) -> None:
        self._reset_deltas()
        self.cancel_event.set()
        super().close()
