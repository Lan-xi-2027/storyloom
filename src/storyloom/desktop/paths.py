"""Desktop storage paths that stay independent of the executable location."""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIRECTORY = "StoryLoom"


def data_root() -> Path:
    """Return the per-user local application-data directory."""
    base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    return base / APP_DIRECTORY


def working_directory() -> Path:
    """Return a stable directory for configuration discovery and .env loading."""
    root = data_root()
    root.mkdir(parents=True, exist_ok=True)
    return root


def runtime_directory() -> Path:
    """Return the package root, including a PyInstaller temporary extraction root."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[2]
