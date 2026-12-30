"""Tiny JSON-backed backend translator."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

SUPPORTED = ("zh-CN", "en-US")


@lru_cache(maxsize=4)
def catalog(language: str) -> dict[str, str]:
    selected = language if language in SUPPORTED else "en-US"
    path = Path(__file__).with_name(f"{selected}.json")
    return json.loads(path.read_text(encoding="utf-8"))


def translate(key: str, language: str = "en-US", **values: object) -> str:
    template = catalog(language).get(key) or catalog("en-US").get(key) or key
    try:
        return template.format(**values)
    except (KeyError, ValueError):
        return template


def negotiate(language: str, accept_language: str = "") -> str:
    if language in SUPPORTED:
        return language
    return "zh-CN" if accept_language.lower().startswith("zh") else "en-US"
