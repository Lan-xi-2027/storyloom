"""pywebview window and in-process configuration/demo reloads."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from storyloom.desktop.runtime import DesktopServer


class DesktopWindow:
    def __init__(self, server: DesktopServer, config_loader: Callable[[], Any]):
        self.server = server
        self.config_loader = config_loader
        self.window: Any = None
        self._closed = False
        self._reloading = False

    def reload(self) -> None:
        """Restart only the loopback service; the native window stays open."""
        if self._closed or self._reloading:
            return
        self._reloading = True
        try:
            self.server.stop()
            config = self.config_loader()
            self.server = DesktopServer(config)
            url = self.server.start()
            if self.window is not None and not self._closed:
                self.window.load_url(url)
        except Exception as exc:
            if self.window is not None and not self._closed:
                message = str(exc).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                self.window.load_html(
                    "<meta charset='utf-8'><title>StoryLoom</title>"
                    "<style>body{font:16px system-ui;background:#171915;color:#eee;padding:3rem}"
                    "pre{white-space:pre-wrap}</style><h1>StoryLoom could not restart</h1>"
                    f"<pre>{message}</pre><p>Close this window and start StoryLoom again.</p>"
                )
        finally:
            self._reloading = False

    def close(self) -> None:
        self._closed = True
        self.server.stop()

    def run(self, create_window: Callable[..., Any], start: Callable[..., None]) -> None:
        self.window = create_window(
            "StoryLoom",
            self.server.url,
            width=1360,
            height=880,
            min_size=(860, 600),
            background_color="#171915",
            text_select=True,
        )
        self.window.events.closed += self.close
        start(private_mode=False)
