"""Isolated smoke test for the built Windows executable; never uses real app data."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path
from urllib.parse import urlparse

import httpx

from storyloom import __version__

ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / "dist" / "desktop" / "StoryLoom" / "StoryLoom.exe"


def wait_url(process: subprocess.Popen, ready: Path) -> str:
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"StoryLoom exited early with code {process.returncode}.")
        if ready.is_file():
            url = ready.read_text(encoding="ascii").strip()
            if url.startswith("http://127.0.0.1:"):
                return url
        time.sleep(0.1)
    raise TimeoutError("The executable did not report a ready loopback URL.")


def wait_image(client: httpx.Client, job_id: str) -> None:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        response = client.get(f"/api/images/jobs/{job_id}")
        response.raise_for_status()
        status = response.json()["status"]
        if status == "succeeded":
            return
        if status == "failed":
            raise RuntimeError("The demo image job failed.")
        time.sleep(0.1)
    raise TimeoutError("The demo image job did not finish.")


def main() -> None:
    if not EXE.is_file():
        raise SystemExit("Build the desktop application first.")
    with tempfile.TemporaryDirectory(prefix="storyloom-exe-smoke-") as directory:
        root = Path(directory)
        archive = EXE.parents[1] / f"StoryLoom-{__version__}-windows-x64-portable.zip"
        with zipfile.ZipFile(archive) as package:
            assert package.testzip() is None
            assert not any(
                name.lower().endswith((".db", ".sqlite", ".env", "config.toml"))
                for name in package.namelist()
            )
            package.extractall(root / "unpacked")
        executable = root / "unpacked" / "StoryLoom" / "StoryLoom.exe"
        assert (root / "unpacked" / "StoryLoom" / "THIRD_PARTY_NOTICES").is_dir()
        environment = os.environ.copy()
        environment["LOCALAPPDATA"] = str(root / "local-data")
        environment.pop("STORYLOOM_CONFIG", None)
        environment.pop("STORYLOOM_LLM_API_KEY", None)
        ready = root / "ready.txt"
        process = subprocess.Popen(
            [str(executable), "--demo", "--no-window", "--ready-file", str(ready)],
            cwd=root,
            env=environment,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            url = wait_url(process, ready)
            port = urlparse(url).port
            with httpx.Client(base_url=url, timeout=30) as client:
                health = client.get("/api/health")
                health.raise_for_status()
                assert health.json() == {"ok": True, "version": __version__, "demo": True}
                assert client.get("/").status_code == 200
                assert client.get("/static/js/pages/promptlab.js").status_code == 200
                settings = client.get("/api/settings").json()
                assert settings["desktop"] is True
                assert len(settings["translations"]["zh-CN"]) > 100
                assert len(client.get("/api/promptlab/styles").json()["items"]) == 5
                articles = client.get("/api/articles").json()["items"]
                assert articles and articles[0]["title"] == "The Last Train to Bellweather"
                stream = ""
                with client.stream(
                    "POST",
                    "/api/writing/generate",
                    json={"mode": "continue", "text": "The station waited."},
                ) as response:
                    response.raise_for_status()
                    for line in response.iter_lines():
                        if line.startswith("data:"):
                            data = json.loads(line[5:])
                            stream += data.get("text", "")
                assert "station lights" in stream
                generation = client.post(
                    "/api/promptlab/generate",
                    json={
                        "source": "A quiet station waits beneath the evening rain.",
                        "style_id": "soft-anime",
                        "scene_count": 3,
                        "width": 1024,
                        "height": 1024,
                        "create_image": True,
                    },
                )
                generation.raise_for_status()
                result = generation.json()
                assert len(result["items"]) == 3
                assert result["items"][0]["final_positive"]
                assert client.get(f"/api/promptlab/runs/{result['id']}/export").is_success
                queued = client.post(
                    "/api/images/generate",
                    json={
                        "prompt_item_id": result["items"][0]["id"],
                        "positive": result["items"][0]["final_positive"],
                        "negative": result["items"][0]["negative_en"],
                        "width": 1024,
                        "height": 1024,
                    },
                )
                queued.raise_for_status()
                job_id = queued.json()["job_id"]
                wait_image(client, job_id)
                images = client.get("/api/images").json()["items"]
                assert len(images) == 1
                image = client.get(f"/api/images/{images[0]['id']}/file")
                image.raise_for_status()
                assert b"StoryLoom demo" in image.content
                backup = client.get("/api/backup/export")
                backup.raise_for_status()
                assert backup.content.startswith(b"PK")
            assert (root / "local-data" / "StoryLoom" / "demo-data" / "storyloom.db").is_file()
            assert not (root / "local-data" / "StoryLoom" / "data").exists()
            print(f"PASS: packaged executable version {__version__}")
            print(f"PASS: loopback URL {url}")
            print("PASS: extracted ZIP, articles, frontend, SSE, prompts, export, image, backup")
            print(f"PASS: isolated data directory, listening port {port}")
        finally:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        assert process.returncode is not None
        print("PASS: process exited after smoke test")


if __name__ == "__main__":
    main()
