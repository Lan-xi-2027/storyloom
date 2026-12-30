"""End-to-end offline demo acceptance flow through the public HTTP API."""

import io
import time
import zipfile

from fastapi.testclient import TestClient

from storyloom.app import create_app
from tests.test_bootstrap import demo_config


def test_complete_offline_demo_workflow(tmp_path):
    config = demo_config(tmp_path)
    with TestClient(create_app(config)) as client:
        assert client.get("/api/setup/status").json()["demo"] is True
        articles = client.get("/api/articles").json()["items"]
        assert articles
        source = client.get(f"/api/articles/{articles[0]['id']}").json()["content"]

        run = client.post(
            "/api/promptlab/generate",
            json={
                "source": source,
                "style_id": "soft-anime",
                "scene_count": 3,
                "width": 1024,
                "height": 1024,
            },
        )
        assert run.status_code == 201, run.text
        result = run.json()
        assert len(result["items"]) == 3
        assert all(item["positive_en"] for item in result["items"])
        assert all(item["positive_zh"] for item in result["items"])

        item = result["items"][0]
        edited = client.patch(
            f"/api/promptlab/items/{item['id']}",
            json={"positive_en": "a quiet station, soft light"},
        )
        assert edited.status_code == 200
        assert "soft light" in edited.json()["final_positive"]
        for fmt in ("json", "csv", "txt"):
            exported = client.get(f"/api/promptlab/runs/{result['id']}/export?format={fmt}")
            assert exported.status_code == 200
            assert exported.content

        queued = client.post(
            "/api/images/generate",
            json={
                "prompt_item_id": item["id"],
                "run_id": result["id"],
                "positive": edited.json()["final_positive"],
                "negative": item["negative_en"],
                "width": 1024,
                "height": 1024,
            },
        )
        assert queued.status_code == 202
        job_id = queued.json()["job_id"]
        for _ in range(100):
            job = client.get(f"/api/images/jobs/{job_id}").json()
            if job["status"] in {"succeeded", "failed"}:
                break
            time.sleep(0.02)
        assert job["status"] == "succeeded", job
        images = client.get("/api/images").json()["items"]
        assert len(images) == 1
        assert b"StoryLoom demo" in client.get(f"/api/images/{images[0]['id']}/file").content

        backup = client.get("/api/backup/export")
        assert backup.status_code == 200
        with zipfile.ZipFile(io.BytesIO(backup.content)) as archive:
            assert "storyloom.db" in archive.namelist()
            config_text = archive.read("config.sanitized.json").decode()
            assert str(tmp_path) not in config_text

        assert client.delete(f"/api/articles/{articles[0]['id']}").status_code == 204
        restored = client.post(
            "/api/backup/restore",
            files={"file": ("backup.zip", backup.content, "application/zip")},
        )
        assert restored.status_code == 200, restored.text
        assert client.get(f"/api/articles/{articles[0]['id']}").status_code == 200
