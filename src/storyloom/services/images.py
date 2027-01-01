"""Image generation orchestration and metadata persistence."""

from __future__ import annotations

import base64
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from storyloom.config import StoryConfig
from storyloom.db import Database, utcnow
from storyloom.providers.image.detect import adopt_local_image_backend
from storyloom.providers.image.registry import create_image
from storyloom.security import safe_child, safe_filename

MIME_EXTENSIONS = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",
}


class ImageService:
    def __init__(self, database: Database, config: StoryConfig):
        self.db = database
        self.config = config

    async def generate(self, payload: dict[str, Any]) -> dict[str, Any]:
        started = time.perf_counter()
        prompt_item_id = payload.get("prompt_item_id")
        run_id = payload.get("run_id")
        width = int(payload.get("width", 1024))
        height = int(payload.get("height", 1024))
        backend = self.config.image.provider
        if backend == "none":
            adopt_local_image_backend(self.config)
            backend = self.config.image.provider
        image_id = self.db.execute(
            "INSERT INTO images(prompt_item_id, run_id, backend, width, height, status, "
            "created_at) "
            "VALUES (?, ?, ?, ?, ?, 'running', ?)",
            (prompt_item_id, run_id, backend, width, height, utcnow()),
        )
        try:
            if backend == "none":
                raise ValueError(
                    "Image generation is disabled. No local ComfyUI (127.0.0.1:8188) or "
                    "A1111 (127.0.0.1:7860) was detected. Start one or select a backend "
                    "in Settings."
                )
            provider = create_image(self.config.image, self.config)
            generated = await provider.generate(payload)
            stored = []
            for result in generated:
                suffix = Path(result["filename"]).suffix.lower()
                if suffix not in {".png", ".jpg", ".jpeg", ".webp", ".svg"}:
                    suffix = ".png"
                timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
                filename = safe_filename(f"{timestamp}-{image_id}{suffix}")
                relative = f"images/{filename}"
                path = safe_child(self.config.data_dir, relative)
                content = base64.b64decode(result["content"], validate=True)
                if len(content) > 50 * 1024 * 1024:
                    raise ValueError("Generated image exceeds the 50 MiB storage limit.")
                path.write_bytes(content)
                stored.append({**result, "path": relative})
            duration = round((time.perf_counter() - started) * 1000)
            first = stored[0] if stored else {}
            self.db.execute(
                "UPDATE images SET path = ?, seed = ?, model = ?, duration_ms = ?, "
                "status = 'completed', error = NULL WHERE id = ?",
                (
                    first.get("path", ""),
                    first.get("seed"),
                    first.get("model", ""),
                    duration,
                    image_id,
                ),
            )
            return {"image_ids": [image_id], "images": stored, "duration_ms": duration}
        except BaseException as exc:
            duration = round((time.perf_counter() - started) * 1000)
            message = str(exc) or exc.__class__.__name__
            self.db.execute(
                "UPDATE images SET status = 'failed', duration_ms = ?, error = ? WHERE id = ?",
                (duration, message[:2000], image_id),
            )
            raise

    def list(self) -> list[dict[str, Any]]:
        return self.db.fetch_all("SELECT * FROM images ORDER BY created_at DESC LIMIT 500")

    def get(self, image_id: int) -> dict[str, Any] | None:
        return self.db.fetch_one("SELECT * FROM images WHERE id = ?", (image_id,))

    def file_path(self, image_id: int) -> Path | None:
        image = self.get(image_id)
        if not image or not image["path"]:
            return None
        path = safe_child(self.config.data_dir, image["path"])
        if not path.is_file():
            return None
        return path

    def retry_payload(self, image_id: int) -> dict[str, Any] | None:
        image = self.get(image_id)
        if not image or not image["prompt_item_id"]:
            return None
        item = self.db.fetch_one(
            "SELECT * FROM prompt_items WHERE id = ?", (image["prompt_item_id"],)
        )
        run = self.db.fetch_one("SELECT * FROM prompt_runs WHERE id = ?", (image["run_id"],))
        if not item or not run:
            return None
        return {
            "prompt_item_id": item["id"],
            "run_id": run["id"],
            "positive": item["final_positive"],
            "negative": item["negative_en"],
            "seed": image["seed"] if image["seed"] is not None else -1,
            "width": run["width"],
            "height": run["height"],
        }
