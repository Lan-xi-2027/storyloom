"""Filesystem and output safety helpers."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi import HTTPException, UploadFile

MAX_IMPORT_BYTES = 10 * 1024 * 1024
MAX_BACKUP_BYTES = 512 * 1024 * 1024


def safe_child(root: Path, relative: str) -> Path:
    if "\x00" in relative:
        raise HTTPException(status_code=400, detail="Invalid path.")
    root = root.resolve()
    candidate = (root / relative).resolve()
    if candidate != root and root not in candidate.parents:
        raise HTTPException(status_code=403, detail="Path traversal is not allowed.")
    return candidate


def safe_filename(value: str, fallback: str = "file") -> str:
    name = Path(value).name
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip(".-")
    return name[:120] or fallback


async def read_limited(upload: UploadFile, maximum: int = MAX_IMPORT_BYTES) -> bytes:
    content = await upload.read(maximum + 1)
    await upload.close()
    if len(content) > maximum:
        raise HTTPException(status_code=413, detail=f"File exceeds the {maximum}-byte limit.")
    return content


def escape_markdown_html(text: str) -> str:
    """Disable raw HTML while retaining harmless Markdown source."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
