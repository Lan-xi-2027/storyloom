"""Safe read-only settings and UI catalogs."""

import json
from pathlib import Path

from fastapi import APIRouter, Request

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("")
def settings(request: Request) -> dict:
    config = request.app.state.config
    i18n_dir = Path(__file__).parents[1] / "i18n"
    return {
        "config": config.public_dict(),
        "demo": config.app.demo_mode,
        "desktop": getattr(request.app.state, "desktop", False),
        "translations": {
            language: json.loads((i18n_dir / f"{language}.json").read_text(encoding="utf-8"))
            for language in ("en-US", "zh-CN")
        },
    }
