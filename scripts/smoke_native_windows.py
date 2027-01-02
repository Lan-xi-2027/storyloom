"""Exercise the packaged native window and database with isolated test data."""

from __future__ import annotations

import asyncio
import ctypes
import os
import sqlite3
import subprocess
import tempfile
import time
import zipfile
from ctypes import wintypes
from pathlib import Path

from storyloom import __version__

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "dist" / "desktop" / f"StoryLoom-{__version__}-windows-x64-portable.zip"
WM_CLOSE = 0x0010
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def window_handle(pid: int, timeout: float = 45) -> int:
    user32 = ctypes.windll.user32
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found: list[int] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def callback(handle: int, _parameter: int, found: list[int] = found) -> bool:
            process_id = wintypes.DWORD()
            user32.GetWindowThreadProcessId(handle, ctypes.byref(process_id))
            if process_id.value == pid and user32.IsWindowVisible(handle):
                length = user32.GetWindowTextLengthW(handle)
                title = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(handle, title, length + 1)
                if title.value == "StoryLoom":
                    found.append(handle)
            return True

        user32.EnumWindows(callback, 0)
        if found:
            return found[0]
        time.sleep(0.2)
    raise TimeoutError("The native StoryLoom window did not appear.")


def demo_business_flow(data_dir: Path) -> None:
    """Run the same direct services packaged in the executable, without any HTTP API."""
    from storyloom.config import StoryConfig
    from storyloom.native.runtime import NativeRuntime

    config = StoryConfig.model_validate(
        {
            "app": {"data_dir": str(data_dir), "demo_mode": True},
            "llm": {"provider": "demo", "model": "local-demo"},
            "image": {"provider": "demo"},
        }
    )
    runtime = NativeRuntime(config)
    try:
        assert runtime.articles.list()[0]["title"] == "The Last Train to Bellweather"

        async def writing() -> str:
            tokens = []
            async for token in runtime.write("continue", "The station waited.", ""):
                tokens.append(token)
            return "".join(tokens)

        assert "station lights" in asyncio.run(writing())
        run = runtime.generate_prompts(
            "A quiet station waits beneath the evening rain.",
            "soft-anime",
            3,
            1024,
            1024,
            False,
        )
        assert len(run["items"]) == 3
        item = run["items"][0]
        runtime.update_prompt(item["id"], {"positive_en": "rainy station lights"})
        assert runtime.export_prompts(run["id"], "json", True)
        result = runtime.generate_image(
            {
                "prompt_item_id": item["id"],
                "run_id": run["id"],
                "positive": item["final_positive"],
                "negative": item["negative_en"],
                "width": 1024,
                "height": 1024,
                "seed": -1,
            }
        )
        assert result["image_ids"]
        assert runtime.restore_backup(runtime.export_backup())["ok"]

        async def agent_turn(session_id: int) -> list[dict]:
            return [
                event async for event in runtime.agent_reply(session_id, "给这篇文章配一张插画", 1)
            ]

        session = runtime.create_agent_session("smoke", 1)
        events = asyncio.run(agent_turn(session["id"]))
        assert events[-1]["type"] == "done"
        assert any(
            event["type"] == "tool_result" and event.get("name") == "generate_images"
            for event in events
        )
        assert any(item["id"] == session["id"] for item in runtime.agent_sessions())
        assert runtime.delete_agent_session(session["id"]) is True

        batch = runtime.extract_characters_batch(None)
        assert batch["articles_total"] == 1
        assert {item["name"] for item in batch["items"]} == {"Mara", "The Porter"}
        relations = runtime.extract_relations()
        assert relations["added"] == 1
        network = runtime.characters_network()
        assert len(network["nodes"]) == 2
        assert len(network["edges"]) == 1
        manual = runtime.create_character_relation(
            {
                "source_id": network["edges"][0]["source_id"],
                "target_id": network["edges"][0]["target_id"],
                "label": "manual check",
                "detail": "added by the smoke test",
            }
        )
        assert runtime.update_character_relation(manual["id"], {"label": "manual"})["label"]
        assert runtime.delete_character_relation(manual["id"]) is True
        alias = runtime.characters.create({"name": "阿绫", "role": "duplicate"})
        keeper = runtime.characters.create(
            {"name": "乐正绫", "aliases": "阿绫", "role": "canonical"}
        )
        assert runtime.organize_characters(use_web=False)["groups"] == []
        merged = runtime.merge_characters(keeper["id"], [alias["id"]])
        assert merged["item"]["name"] == "乐正绫"
        assert "阿绫" in merged["item"]["aliases"]
        assert runtime.characters.get(alias["id"]) is None
        outfit = runtime.generate_outfit({"name": "Mara", "role": "Traveler"}, [], use_web=False)
        assert outfit["outfit"] and outfit["images"] == 0 and outfit["queries"] == []
        assert (
            runtime.characters.update(keeper["id"], {"outfit": outfit["outfit"]})["outfit"]
            == outfit["outfit"]
        )
    finally:
        runtime.close()


def main() -> None:
    if not ARCHIVE.is_file():
        raise SystemExit("Build the native desktop application first.")
    with tempfile.TemporaryDirectory(prefix="storyloom-native-exe-") as directory:
        root = Path(directory)
        with zipfile.ZipFile(ARCHIVE) as package:
            assert package.testzip() is None
            names = package.namelist()
            assert not any(
                name.lower().endswith((".db", ".sqlite", ".env", "config.toml")) for name in names
            )
            forbidden = (
                "webview",
                "web/templates",
                "web/static",
            )
            assert not any(any(part in name.lower() for part in forbidden) for name in names)
            normalized = [name.replace("\\", "/").lower() for name in names]
            assert any(name.endswith("storyloom/mobile/static/index.html") for name in normalized)
            assert not any("mobile_sync.json" in name for name in normalized)
            package.extractall(root / "unpacked")
        executable = root / "unpacked" / "StoryLoom" / "StoryLoom.exe"
        assert executable.is_file()
        environment = os.environ.copy()
        environment["LOCALAPPDATA"] = str(root / "local-data")
        environment.pop("STORYLOOM_CONFIG", None)
        environment.pop("STORYLOOM_LLM_API_KEY", None)
        # Start minimized without activating so the smoke test never steals focus
        # from whatever the user has open on screen.
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = 7  # SW_SHOWMINNOACTIVE
        process = subprocess.Popen(
            [str(executable), "--demo"], cwd=root, env=environment, startupinfo=startup
        )
        try:
            handle = window_handle(process.pid)
            assert process.poll() is None
            time.sleep(2)
            ctypes.windll.user32.PostMessageW(handle, WM_CLOSE, 0, 0)
            process.wait(timeout=20)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)
        assert process.returncode == 0, process.returncode
        demo_data = root / "local-data" / "StoryLoom" / "demo-data"
        assert (demo_data / "storyloom.db").is_file()
        assert not (root / "local-data" / "StoryLoom" / "data").exists()
        demo_business_flow(demo_data)
        connection = sqlite3.connect(demo_data / "storyloom.db")
        try:
            assert connection.execute("SELECT COUNT(*) FROM prompt_runs").fetchone()[0] >= 1
            assert connection.execute("SELECT COUNT(*) FROM images").fetchone()[0] >= 1
        finally:
            connection.close()
        print(f"PASS: packaged native executable {__version__}")
        print("PASS: native StoryLoom window opened and WM_CLOSE exited with code 0")
        print(
            "PASS: mobile static assets bundled; no WebView, legacy web frontend or "
            "bundled user data"
        )
        print(
            "PASS: isolated SQLite, streaming writing, prompts, image, agent, "
            "export, backup/restore, character outfit"
        )


if __name__ == "__main__":
    main()
