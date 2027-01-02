# ruff: noqa: RUF001
"""Offscreen Tk tests for the native Mobile sync page (no visible windows are shown)."""

from __future__ import annotations

import socket
import time
import tkinter as tk
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from storyloom.desktop.config import desktop_config
from storyloom.mobile import MobileSyncService
from storyloom.native.runtime import NativeRuntime

MOBILE_TEXT = {
    "nav.mobile": "手机同步",
    "mobile.subtitle": "在同一个 Wi-Fi 下用手机浏览器访问电脑端的 StoryLoom",
    "mobile.statusTitle": "手机同步",
    "mobile.statusHint": "开启后手机会看到电脑端的数据",
    "mobile.running": "运行中",
    "mobile.stopped": "未开启",
    "mobile.start": "开启手机同步",
    "mobile.stop": "停止同步",
    "mobile.refresh": "刷新状态",
    "mobile.starting": "正在启动或停止手机同步",
    "mobile.startFailed": "启动失败",
    "mobile.addressesTitle": "手机访问地址",
    "mobile.addressesHint": "开启后这里会显示手机访问地址",
    "mobile.copy": "复制",
    "mobile.copied": "已复制",
    "mobile.noLan": "没有检测到局域网地址",
    "mobile.tokenTitle": "配对令牌",
    "mobile.tokenHint": "令牌只保存在手机浏览器里",
    "mobile.show": "显示",
    "mobile.hide": "隐藏",
    "mobile.regenerate": "重新生成令牌",
    "mobile.regenerateConfirm": "重新生成后已配对的手机需要重新扫码",
    "mobile.regenerateDone": "令牌已更新",
    "mobile.qrHint": "用手机相机扫码打开 StoryLoom",
    "mobile.qrUnavailable": "未安装二维码组件，请复制上方地址",
    "mobile.helpTitle": "连接提示",
    "mobile.helpWifi": "手机和电脑连接同一个 Wi-Fi",
    "mobile.helpFirewall": "Windows 防火墙请允许专用网络访问",
    "mobile.helpAp": "路由器开启 AP 隔离时手机无法访问电脑",
    "mobile.helpSecurity": "仅在信任的局域网内开启",
    "mobile.helpNoImages": "手机端不提供生图功能",
    "mobile.unavailable": "手机同步不可用",
    "mobile.clients": "{count} 台设备已连接",
    "mobile.lastSeen": "最近访问 {time}",
}


class FakeApp:
    def __init__(self, runtime: Any, root: tk.Tk):
        self.runtime = runtime
        self.root = root
        self.statuses: list[str] = []
        self.errors: list[str] = []

    def t(self, key: str) -> str:
        return MOBILE_TEXT.get(key, key)

    def set_status(self, text: str) -> None:
        self.statuses.append(text)

    def show_error(self, message: str) -> None:
        self.errors.append(message)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _pump(root: tk.Tk, predicate, timeout: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        root.update()
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


@pytest.fixture()
def env(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    config = desktop_config(demo=True)
    config.app.data_dir = str(tmp_path / "data")
    config.app.demo_mode = True
    config.llm.provider = "demo"
    config.llm.model = "local-demo"
    rt = NativeRuntime(config)
    svc = MobileSyncService(rt, autostart=False)
    svc._state["bind"] = "127.0.0.1"
    svc._state["port"] = _free_port()
    svc._save_state()
    rt.mobile_sync = svc
    root = tk.Tk()
    root.withdraw()
    frame = tk.Frame(root)
    frame.pack(fill="both", expand=True)
    app = FakeApp(rt, root)
    try:
        yield root, frame, app, rt, svc
    finally:
        try:
            svc.stop()
        finally:
            rt.close()
            root.destroy()


def test_mobile_page_builds_and_shows_stopped_state(env):
    root, frame, app, _rt, svc = env
    from storyloom.native.mobile import MobileSyncPage

    page = MobileSyncPage(frame, app)
    page.pack(fill="both", expand=True)
    root.update()
    assert page.status_label.cget("text") == "未开启"
    assert page.toggle_btn.cget("text") == "开启手机同步"
    assert page.urls_hint.cget("text") == "开启后这里会显示手机访问地址"
    assert page.token_entry.get() and "…" in page.token_entry.get()
    assert page._qr_photo is None
    assert page.clients_label.cget("text") == ""
    assert app.errors == []
    page._toggle_token()
    assert page.token_entry.get() == svc.token
    assert page.token_toggle.cget("text") == "隐藏"
    page._toggle_token()
    assert page.token_entry.get() != svc.token and "…" in page.token_entry.get()
    page._copy_token()
    assert root.clipboard_get() == svc.token
    assert app.statuses[-1] == "已复制"


def test_mobile_page_starts_and_stops_real_server(env):
    root, frame, app, _rt, svc = env
    from storyloom.native.mobile import MobileSyncPage

    page = MobileSyncPage(frame, app)
    page.pack(fill="both", expand=True)
    root.update()
    page._toggle()
    assert _pump(root, lambda: bool(page._status.get("running")), 20.0), app.statuses
    port = int(page._status["port"])
    assert port == svc.port
    assert page.status_label.cget("text") == "运行中"
    assert page.toggle_btn.cget("text") == "停止同步"
    assert page._busy is False
    assert page.clients_label.cget("text")
    assert httpx.get(f"http://127.0.0.1:{port}/api/mobile/ping", timeout=5.0).json()["ok"] is True
    if page._status.get("urls"):
        assert (
            page._qr_photo is not None
            or page.qr_hint.cget("text") == "未安装二维码组件，请复制上方地址"
        )
    page._toggle()
    assert _pump(root, lambda: not page._status.get("running") and page._busy is False, 20.0)
    assert page.status_label.cget("text") == "未开启"
    with pytest.raises(httpx.HTTPError):
        httpx.get(f"http://127.0.0.1:{port}/api/mobile/ping", timeout=1.0)
    assert app.errors == []


def test_mobile_page_without_service_shows_unavailable(env):
    root, _frame, _app, _rt, _svc = env
    from storyloom.native.mobile import MobileSyncPage

    bare = SimpleNamespace(mobile_sync=None)
    bare_app = FakeApp(bare, root)
    holder = tk.Frame(root)
    page = MobileSyncPage(holder, bare_app)
    root.update()
    assert page.status_label.cget("text") == "未开启"
    assert page.error_label.cget("text") == "手机同步不可用"
    page._toggle()
    assert page.error_label.cget("text") == "手机同步不可用"
    assert page._busy is False
    assert page.toggle_btn.cget("text") == "开启手机同步"
