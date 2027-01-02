# ruff: noqa: RUF001
"""LAN mobile-sync server lifecycle, persisted pairing state, and LAN discovery.

The server is only started on demand (the desktop "Mobile sync" page) and binds
``0.0.0.0`` on a private-network port.  Pairing state lives in
``<data_dir>/mobile_sync.json`` (never in the portable backup): a random token,
the preferred port, the bind address and whether the user last enabled it.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import secrets
import socket
import tempfile
import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from storyloom import __version__

from .constants import (
    MOBILE_DEFAULT_BIND,
    MOBILE_DEFAULT_PORT,
    MOBILE_MAX_PORT_ATTEMPTS,
    MOBILE_STATE_FILE,
)

STATE_VERSION = 1
START_TIMEOUT_SECONDS = 12.0
STOP_TIMEOUT_SECONDS = 8.0
MIN_TOKEN_LENGTH = 16
_LAN_NETWORKS = (
    ("192.168.0.0/16", 0),
    ("10.0.0.0/8", 1),
    ("172.16.0.0/12", 2),
    ("169.254.0.0/16", 3),
)


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def new_token() -> str:
    return secrets.token_urlsafe(24)


def _lan_rank(address: str) -> int:
    import ipaddress

    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return 99
    for network, rank in _LAN_NETWORKS:
        if ip in ipaddress.ip_network(network):
            return rank
    return 98


def _is_lan_address(address: str) -> bool:
    import ipaddress

    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if ip.version != 4 or ip.is_loopback or ip.is_unspecified or ip.is_multicast:
        return False
    return any(ip in ipaddress.ip_network(network) for network, _rank in _LAN_NETWORKS)


def lan_ips() -> list[str]:
    """Best-effort list of private IPv4 addresses of this computer (no network I/O).

    Uses the hostname lookup plus UDP ``connect`` probes, which only ask the OS
    routing table which local interface would be used and send no packets.
    """
    found: set[str] = set()
    with contextlib.suppress(OSError):
        _name, _aliases, addresses = socket.gethostbyname_ex(socket.gethostname())
        found.update(str(address) for address in addresses)
    for target in ("192.168.0.1", "10.255.255.255", "172.16.0.1", "8.8.8.8"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.settimeout(0.05)
                probe.connect((target, 9))
                found.add(str(probe.getsockname()[0]))
        except OSError:
            continue
    usable = sorted(
        (address for address in found if _is_lan_address(address)),
        key=lambda address: (_lan_rank(address), address),
    )
    return usable


def port_available(bind: str, port: int) -> bool:
    """Whether ``bind:port`` can currently be bound for listening."""
    if not 1 <= int(port) <= 65535:
        return False
    family = socket.AF_INET6 if ":" in bind else socket.AF_INET
    try:
        with socket.socket(family, socket.SOCK_STREAM) as probe:
            probe.bind((bind, int(port)))
    except OSError:
        return False
    return True


class _StartupCapture(logging.Handler):
    """Collect uvicorn error lines during startup (e.g. address already in use)."""

    def __init__(self) -> None:
        super().__init__(level=logging.ERROR)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:  # pragma: no cover - logging glue
        with contextlib.suppress(Exception):
            self.messages.append(str(record.getMessage()))


class MobileSyncService:
    """Own the optional LAN uvicorn server and its persisted pairing state."""

    def __init__(
        self,
        runtime: Any,
        notify: Callable[[str], None] | None = None,
        *,
        autostart: bool = True,
    ):
        self.runtime = runtime
        self.notify = notify
        self._lock = threading.RLock()
        self._stats_lock = threading.Lock()
        self._server: Any = None
        self._thread: threading.Thread | None = None
        self._running = False
        self._error: str | None = None
        self._state_error: str | None = None
        self._last_server_error: str | None = None
        self._last_seen: str | None = None
        self._clients: set[str] = set()
        self._last_change: dict[str, Any] | None = None
        self._state_path = Path(runtime.data_dir) / MOBILE_STATE_FILE
        self._state = self._load_state()
        if autostart and self._state.get("enabled"):
            try:
                self.start()
            except Exception as exc:
                # Never let a failed auto-start crash the desktop runtime.
                self._error = str(exc)

    # -- persisted state -----------------------------------------------------------
    def _default_state(self) -> dict[str, Any]:
        return {
            "version": STATE_VERSION,
            "port": MOBILE_DEFAULT_PORT,
            "token": new_token(),
            "bind": MOBILE_DEFAULT_BIND,
            "enabled": False,
        }

    def _load_state(self) -> dict[str, Any]:
        state = self._default_state()
        path = self._state_path
        try:
            if path.is_file():
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    port = raw.get("port")
                    if isinstance(port, int) and not isinstance(port, bool) and 1 <= port <= 65535:
                        state["port"] = port
                    token = raw.get("token")
                    if isinstance(token, str) and MIN_TOKEN_LENGTH <= len(token) <= 200:
                        state["token"] = token
                    bind = raw.get("bind")
                    if isinstance(bind, str) and bind.strip() and len(bind) <= 64:
                        state["bind"] = bind.strip()
                    state["enabled"] = bool(raw.get("enabled", False))
            else:
                self._write_state_file(state)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            self._state_error = f"无法读取 {path.name}：{exc}"
            # Rotate a fresh token in memory only; never reuse an unreadable file's value.
        return state

    def _write_state_file(self, state: dict[str, Any]) -> None:
        path = self._state_path
        payload = json.dumps({**state, "version": STATE_VERSION}, ensure_ascii=False, indent=2)
        temporary: str | None = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary = tempfile.mkstemp(
                prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
            )
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(payload + "\n")
            with contextlib.suppress(OSError):
                os.chmod(temporary, 0o600)
            os.replace(temporary, path)
            self._state_error = None
        except OSError as exc:
            if temporary:
                with contextlib.suppress(OSError):
                    os.unlink(temporary)
            self._state_error = f"无法保存 {path.name}：{exc}"

    def _save_state(self, **changes: Any) -> None:
        self._state.update(changes)
        self._write_state_file(self._state)

    # -- lightweight accessors -----------------------------------------------------
    @property
    def token(self) -> str:
        return str(self._state["token"])

    @property
    def port(self) -> int:
        return int(self._state["port"])

    @property
    def running(self) -> bool:
        return bool(self._running)

    @property
    def state_path(self) -> Path:
        return self._state_path

    def status(self) -> dict[str, Any]:
        with self._lock:
            running = bool(self._running and self._thread is not None and self._thread.is_alive())
            port = int(self._state["port"])
            token = str(self._state["token"])
            bind = str(self._state.get("bind") or MOBILE_DEFAULT_BIND)
            addresses = lan_ips()
            urls = (
                [f"http://{address}:{port}/m/?token={token}" for address in addresses]
                if running
                else []
            )
            error = self._error or self._state_error
            hint = "" if addresses else "未检测到局域网地址：请检查 Wi-Fi 或手机热点连接。"
            with self._stats_lock:
                clients = len(self._clients)
                last_seen = self._last_seen
                last_change = dict(self._last_change) if self._last_change else None
            config = getattr(self.runtime, "config", None)
            app_config = getattr(config, "app", None)
            return {
                "running": running,
                "host": addresses[0] if addresses else "127.0.0.1",
                "bind": bind,
                "port": port,
                "urls": urls,
                "token": token,
                "lan_ips": addresses,
                "local_url": f"http://127.0.0.1:{port}/m/?token={token}" if running else "",
                "clients": clients,
                "last_seen": last_seen,
                "last_change": last_change,
                "error": error,
                "hint": hint,
                "demo": bool(getattr(app_config, "demo_mode", False)),
                "version": __version__,
                "enabled": bool(self._state.get("enabled")),
            }

    # -- client statistics / change notifications -----------------------------------
    def record_client(self, host: str | None) -> None:
        with self._stats_lock:
            if host:
                self._clients.add(str(host))
            self._last_seen = _utcnow_iso()

    def notify_change(self, domain: str) -> None:
        with self._stats_lock:
            self._last_change = {"domain": str(domain), "at": _utcnow_iso()}
        callback = self.notify
        if callback is not None:
            # A desktop UI callback must never break a phone request.
            with contextlib.suppress(Exception):
                callback(str(domain))

    # -- server lifecycle -----------------------------------------------------------
    def _find_port(self, bind: str, preferred: int) -> int | None:
        for offset in range(MOBILE_MAX_PORT_ATTEMPTS):
            candidate = preferred + offset
            if candidate > 65535:
                break
            if port_available(bind, candidate):
                return candidate
        return None

    def _run_server(self, server: Any) -> None:
        try:
            server.run()
        except BaseException as exc:  # SystemExit from uvicorn on bind failure
            self._last_server_error = str(exc) or exc.__class__.__name__
        finally:
            with self._stats_lock:
                self._running = False

    def _wait_ready(self, server: Any, thread: threading.Thread) -> bool:
        deadline = time.monotonic() + START_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            if getattr(server, "started", False):
                return True
            if not thread.is_alive():
                return False
            time.sleep(0.02)
        return bool(getattr(server, "started", False))

    def start(self) -> dict[str, Any]:
        """Start the LAN server (idempotent).  Raises ``RuntimeError`` on failure."""
        with self._lock:
            if self._running and self._server is not None:
                return self.status()
            import uvicorn

            from .app import create_mobile_app

            self._error = None
            self._last_server_error = None
            bind = str(self._state.get("bind") or MOBILE_DEFAULT_BIND)
            preferred = int(self._state.get("port") or MOBILE_DEFAULT_PORT)
            port = self._find_port(bind, preferred)
            if port is None:
                last_port = min(65535, preferred + MOBILE_MAX_PORT_ATTEMPTS - 1)
                message = (
                    f"端口 {preferred}-{last_port} 都被占用，手机同步无法启动。"
                    "请关闭占用端口的程序后重试。"
                )
                self._error = message
                self._save_state(enabled=False)
                raise RuntimeError(message)
            try:
                app = create_mobile_app(self.runtime, service=self)
                config = uvicorn.Config(
                    app,
                    host=bind,
                    port=port,
                    log_level="warning",
                    access_log=False,
                    log_config=None,
                    lifespan="off",
                    timeout_graceful_shutdown=2,
                )
                server = uvicorn.Server(config)
                # uvicorn skips signal handlers off the main thread, but be explicit.
                server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
            except Exception as exc:
                message = f"手机同步服务初始化失败：{exc}"
                self._error = message
                self._save_state(enabled=False)
                raise RuntimeError(message) from exc
            capture = _StartupCapture()
            logger = logging.getLogger("uvicorn.error")
            logger.addHandler(capture)
            thread = threading.Thread(
                target=self._run_server,
                args=(server,),
                name="storyloom-mobile-sync",
                daemon=True,
            )
            self._server = server
            self._thread = thread
            try:
                thread.start()
                ready = self._wait_ready(server, thread)
            finally:
                logger.removeHandler(capture)
            if not ready:
                server.should_exit = True
                server.force_exit = True
                with contextlib.suppress(Exception):
                    thread.join(timeout=5)
                self._server = None
                self._thread = None
                detail = ""
                if capture.messages:
                    detail = capture.messages[-1]
                elif self._last_server_error:
                    detail = self._last_server_error
                elif port_available(bind, port):
                    detail = "服务未能在限定时间内启动。"
                else:
                    detail = f"端口 {port} 被占用。"
                message = f"手机同步服务启动失败：{detail}"
                self._error = message
                self._save_state(enabled=False)
                raise RuntimeError(message)
            self._running = True
            self._error = None
            with self._stats_lock:
                self._clients.clear()
                self._last_seen = None
            self._save_state(enabled=True, port=port)
            return self.status()

    def _stop_locked(self, *, mark_disabled: bool) -> bool:
        server, thread = self._server, self._thread
        was_running = bool(self._running or server is not None)
        if mark_disabled and self._state.get("enabled"):
            self._state["enabled"] = False
            self._write_state_file(self._state)
        if server is None:
            self._running = False
            return False
        server.should_exit = True
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=STOP_TIMEOUT_SECONDS)
            if thread.is_alive():
                server.force_exit = True
                thread.join(timeout=2.0)
        stopped = thread is None or not thread.is_alive()
        self._server = None
        self._thread = None
        self._running = False
        if not stopped:
            self._error = "手机同步服务未能及时停止，请稍后重试或重启应用。"
        return bool(was_running and stopped)

    def stop(self) -> bool:
        """Gracefully stop the LAN server.  Returns ``True`` when it was running and stopped."""
        with self._lock:
            return self._stop_locked(mark_disabled=True)

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self.stop()

    def regenerate_token(self) -> dict[str, Any]:
        """Rotate the pairing token (and restart the server when it is running)."""
        with self._lock:
            was_running = bool(self._running)
            if was_running:
                self._stop_locked(mark_disabled=False)
            self._state["token"] = new_token()
            self._write_state_file(self._state)
            if was_running:
                self.start()
            return self.status()
