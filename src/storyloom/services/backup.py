"""Portable data archives with staging validation and safe restore."""

from __future__ import annotations

import io
import json
import shutil
import zipfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from storyloom.config import StoryConfig
from storyloom.db import Database
from storyloom.security import safe_child

ARCHIVE_DB = "storyloom.db"
ARCHIVE_CONFIG = "config.sanitized.json"
MAX_FILES = 10_000
MAX_MEMBER = 100 * 1024 * 1024


def sanitized_config(config: StoryConfig) -> dict[str, Any]:
    data = config.public_dict()
    data["app"]["data_dir"] = "./data"
    data["llm"].pop("api_key_configured", None)
    return data


def export_archive(database: Database, config: StoryConfig) -> bytes:
    database.initialize()
    snapshot = database.backup("export")
    output = io.BytesIO()
    try:
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.write(snapshot, ARCHIVE_DB)
            archive.writestr(
                ARCHIVE_CONFIG,
                json.dumps(sanitized_config(config), ensure_ascii=False, indent=2),
            )
            archive.writestr(
                "manifest.json",
                json.dumps(
                    {
                        "format": "storyloom-backup",
                        "version": 1,
                        "created_at": datetime.now(UTC).isoformat(),
                    },
                    indent=2,
                ),
            )
            image_dir = database.data_dir / "images"
            for path in sorted(image_dir.rglob("*")) if image_dir.exists() else []:
                if path.is_file():
                    archive.write(path, path.relative_to(database.data_dir).as_posix())
    finally:
        snapshot.unlink(missing_ok=True)
    return output.getvalue()


def _validate_member(info: zipfile.ZipInfo) -> None:
    path = PurePosixPath(info.filename)
    if (
        path.is_absolute()
        or ".." in path.parts
        or "\\" in info.filename
        or (path.parts and ":" in path.parts[0])
        or (info.is_dir() and not info.filename.endswith("/"))
    ):
        raise ValueError(f"Unsafe archive path: {info.filename}")
    if info.file_size > MAX_MEMBER:
        raise ValueError(f"Archive member is too large: {info.filename}")


def _extract_staging(content: bytes, staging: Path) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            members = archive.infolist()
            if len(members) > MAX_FILES:
                raise ValueError("Archive contains too many files.")
            if archive.testzip() is not None:
                raise ValueError("Archive CRC validation failed.")
            total = sum(info.file_size for info in members)
            if total > 1024 * 1024 * 1024:
                raise ValueError("Uncompressed archive exceeds the 1 GiB limit.")
            for info in members:
                _validate_member(info)
            names = {info.filename for info in members}
            if ARCHIVE_DB not in names:
                raise ValueError("Archive does not contain storyloom.db.")
            for info in members:
                if info.is_dir():
                    continue
                path = PurePosixPath(info.filename)
                if path.parts[0] not in {"images"} and info.filename not in {
                    ARCHIVE_DB,
                    ARCHIVE_CONFIG,
                    "manifest.json",
                }:
                    raise ValueError(f"Unexpected archive member: {info.filename}")
                if path.parts[0] == "images" and len(path.parts) != 2:
                    raise ValueError("Images must be stored directly under images/.")
                destination = safe_child(staging, info.filename)
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as source, destination.open("wb") as target:
                    shutil.copyfileobj(source, target, length=1024 * 1024)
    except zipfile.BadZipFile as exc:
        raise ValueError("The uploaded file is not a valid ZIP archive.") from exc


def restore_archive(database: Database, content: bytes) -> dict[str, Any]:
    staging = database.data_dir / ".restore-staging"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    try:
        _extract_staging(content, staging)
        restore_point = database.restore(staging / ARCHIVE_DB)
        incoming_images = staging / "images"
        destination_images = database.data_dir / "images"
        if incoming_images.is_dir():
            destination_images.mkdir(exist_ok=True)
            for source in incoming_images.iterdir():
                if source.is_file():
                    target = safe_child(destination_images, source.name)
                    if target.exists():
                        target = target.with_name(
                            f"restored-{datetime.now(UTC).timestamp():.0f}-{source.name}"
                        )
                    shutil.copy2(source, target)
        return {
            "ok": True,
            "restore_point": restore_point.name,
            "message": "Restore completed. The previous database was preserved in backups/.",
        }
    finally:
        shutil.rmtree(staging, ignore_errors=True)
