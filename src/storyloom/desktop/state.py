"""Small non-secret desktop launch preference, stored separately from user content."""

from __future__ import annotations

import json
from pathlib import Path

from storyloom.desktop.paths import working_directory


def launch_file() -> Path:
    return working_directory() / "desktop.json"


def demo_enabled() -> bool:
    try:
        return json.loads(launch_file().read_text(encoding="utf-8")).get("demo") is True
    except (OSError, ValueError, TypeError):
        return False


def set_demo(enabled: bool) -> None:
    launch_file().write_text(json.dumps({"demo": enabled}, indent=2) + "\n", encoding="utf-8")
