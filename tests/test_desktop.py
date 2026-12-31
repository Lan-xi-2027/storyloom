"""Desktop storage, loopback lifecycle, and isolated demo tests."""

import json
import logging
import threading

import httpx
from fastapi.testclient import TestClient

from storyloom.app import create_app
from storyloom.desktop.paths import data_root, working_directory
from storyloom.desktop.runtime import DesktopServer, desktop_config
from storyloom.desktop.state import demo_enabled, set_demo
from storyloom.desktop.window import DesktopWindow
from storyloom.routes.setup import _render_toml
from tests.test_bootstrap import demo_config


def test_desktop_paths_and_preference(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert data_root() == tmp_path / "StoryLoom"
    assert working_directory() == tmp_path / "StoryLoom"
    assert not demo_enabled()
    set_demo(True)
    assert demo_enabled()
    assert json.loads((tmp_path / "StoryLoom" / "desktop.json").read_text()) == {"demo": True}


def test_desktop_config_does_not_use_executable_data(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    config = desktop_config(demo=True)
    assert config.data_dir == tmp_path / "StoryLoom" / "demo-data"
    assert config.app.demo_mode


def test_desktop_logging_supports_windowed_process_without_stdout(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.stdout", None)
    monkeypatch.setattr("sys.stderr", None)
    server = DesktopServer(demo_config(tmp_path))
    assert server.server.config.use_colors is False
    server.server.config.configure_logging()
    formatter = logging.getLogger("uvicorn").handlers[0].formatter
    assert formatter.use_colors is False


def test_desktop_server_full_demo_and_clean_shutdown(tmp_path):
    server = DesktopServer(demo_config(tmp_path))
    try:
        url = server.start()
        assert url.startswith("http://127.0.0.1:")
        with httpx.Client(base_url=url, timeout=15) as client:
            assert client.get("/api/health").json()["demo"] is True
            assert client.get("/api/settings").json()["desktop"] is True
            assert client.get("/api/articles").json()["items"]
            response = client.post(
                "/api/promptlab/generate",
                json={
                    "source": "A quiet station waits in the rain.",
                    "style_id": "soft-anime",
                    "scene_count": 3,
                    "width": 1024,
                    "height": 1024,
                    "create_image": True,
                },
            )
            assert response.status_code == 201, response.text
            assert len(response.json()["items"]) == 3
    finally:
        server.stop()
    assert not server.thread.is_alive()


def test_desktop_demo_restart_preserves_normal_data(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.chdir(tmp_path)
    server = DesktopServer(demo_config(tmp_path / "unconfigured"))
    with TestClient(create_app(demo_config(tmp_path / "browser"))) as client:
        assert client.post("/api/setup/demo").status_code == 404
    try:
        url = server.start()
        with httpx.Client(base_url=url, timeout=5) as client:
            response = client.post("/api/setup/demo")
            assert response.status_code == 200
            assert response.json()["restart_required"] is True
            assert demo_enabled()
    finally:
        server.stop()
    assert not (tmp_path / "config.toml").exists()
    assert desktop_config(demo=demo_enabled()).data_dir.name == "demo-data"


def test_desktop_wizard_keeps_stable_data_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = desktop_config()
    config.source_path = None
    text = _render_toml(config)
    assert 'data_dir = "./data"' in text
    assert 'api_key_env = "STORYLOOM_LLM_API_KEY"' in text
    assert "example-secret-value" not in text


def test_restart_callback_runs_off_request_thread(tmp_path):
    server = DesktopServer(demo_config(tmp_path))
    caller = threading.current_thread().name
    called = threading.Event()
    server.on_restart = called.set
    try:
        server.start()
        server.request_restart()
        assert called.wait(2)
        assert server.restart_requested
        assert caller != "storyloom-restart"
    finally:
        server.stop()


def test_window_reload_uses_new_configuration_and_keeps_window(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.chdir(tmp_path)
    server = DesktopServer(demo_config(tmp_path / "initial"))
    shell = DesktopWindow(server, lambda: desktop_config(demo=True))
    try:
        server.start()
        shell.window = type(
            "Window", (), {"load_url": lambda self, url: setattr(self, "url", url)}
        )()
        shell.reload()
        assert shell.server is not server
        assert shell.server.config.app.demo_mode
        assert shell.window.url.startswith("http://127.0.0.1:")
        assert not server.thread.is_alive()
        assert shell.server.thread.is_alive()
    finally:
        shell.close()
