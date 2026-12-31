"""Loopback-only server lifecycle shared by the desktop window and tests."""

from __future__ import annotations

import socket
import threading
import time
from pathlib import Path

import httpx
import uvicorn

from storyloom.app import create_app
from storyloom.config import StoryConfig, load_config
from storyloom.desktop.paths import working_directory


def desktop_config(*, demo: bool = False, config_path: str | None = None) -> StoryConfig:
    """Load normal desktop configuration, or an isolated optional demo workspace."""
    root = working_directory()
    if demo:
        return StoryConfig.model_validate(
            {
                "app": {"data_dir": str(root / "demo-data"), "demo_mode": True},
                "llm": {"provider": "demo", "model": "local-demo"},
                "image": {"provider": "demo"},
            }
        )
    return load_config(explicit=config_path)


def available_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


class DesktopServer:
    """Own a uvicorn server without opening a browser or exposing a network interface."""

    def __init__(self, config: StoryConfig, *, port: int | None = None):
        self.config = config
        self.port = port or available_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.restart_requested = False
        self.on_restart = None
        self.app = create_app(config, desktop=True)
        self.server = uvicorn.Server(
            uvicorn.Config(
                self.app,
                host="127.0.0.1",
                port=self.port,
                log_level="warning",
                access_log=False,
                # A windowed PyInstaller process has no standard output streams.
                # Uvicorn's default colored formatter assumes that they exist.
                use_colors=False,
            )
        )
        self.thread = threading.Thread(target=self.server.run, name="storyloom-local", daemon=True)
        self.app.state.request_restart = self.request_restart

    def request_restart(self) -> None:
        self.restart_requested = True
        callback = self.on_restart or self.stop
        threading.Thread(target=callback, name="storyloom-restart", daemon=True).start()

    def start(self, timeout: float = 20) -> str:
        self.thread.start()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not self.thread.is_alive():
                raise RuntimeError("The local StoryLoom service stopped during startup.")
            if self.server.started:
                try:
                    response = httpx.get(f"{self.url}/api/health", timeout=1)
                    if response.is_success and response.json().get("ok"):
                        return self.url
                except (httpx.HTTPError, ValueError):
                    pass
            time.sleep(0.05)
        self.stop()
        raise TimeoutError("The local StoryLoom service did not become ready in time.")

    def stop(self, timeout: float = 10) -> None:
        self.server.should_exit = True
        if self.thread.is_alive() and self.thread is not threading.current_thread():
            self.thread.join(timeout=timeout)
        if self.thread.is_alive():
            raise RuntimeError("The local StoryLoom service did not stop cleanly.")

    @property
    def data_dir(self) -> Path:
        return self.config.data_dir
