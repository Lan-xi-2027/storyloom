"""Built-in and user-defined style templates."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

BUILTIN_STYLES = Path(__file__).parents[1] / "resources" / "styles"
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


class StyleTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1, max_length=120)
    name_en: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    style: str = Field(default="", max_length=10_000)
    positive: str = Field(default="", max_length=10_000)
    negative: str = Field(default="", max_length=10_000)
    notes: str = Field(default="", max_length=2000)


def _style_path(data_dir: Path, style_id: str) -> Path:
    if not ID_PATTERN.fullmatch(style_id):
        raise ValueError("Invalid style id.")
    return data_dir / "styles" / f"{style_id}.yaml"


def load_builtin_styles() -> list[StyleTemplate]:
    styles = []
    for path in sorted(BUILTIN_STYLES.glob("*.yaml")):
        styles.append(
            StyleTemplate.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        )
    return styles


def list_styles(data_dir: Path) -> list[StyleTemplate]:
    styles = {style.id: style for style in load_builtin_styles()}
    user_dir = data_dir / "styles"
    if user_dir.is_dir():
        for path in sorted(user_dir.glob("*.yaml")):
            try:
                style = StyleTemplate.model_validate(
                    yaml.safe_load(path.read_text(encoding="utf-8"))
                )
            except (ValueError, yaml.YAMLError):
                continue
            styles[style.id] = style
    return list(styles.values())


def get_style(data_dir: Path, style_id: str) -> StyleTemplate | None:
    return next((style for style in list_styles(data_dir) if style.id == style_id), None)


def parse_style(content: bytes, filename: str) -> StyleTemplate:
    if len(content) > 1024 * 1024:
        raise ValueError("Style files are limited to 1 MiB.")
    try:
        text = content.decode("utf-8-sig")
        raw = json.loads(text) if filename.lower().endswith(".json") else yaml.safe_load(text)
        return StyleTemplate.model_validate(raw)
    except (UnicodeDecodeError, json.JSONDecodeError, yaml.YAMLError, ValueError) as exc:
        raise ValueError(f"Invalid style template: {exc}") from exc


def save_style(data_dir: Path, style: StyleTemplate) -> None:
    directory = data_dir / "styles"
    directory.mkdir(parents=True, exist_ok=True)
    content = yaml.safe_dump(style.model_dump(), allow_unicode=True, sort_keys=False)
    _style_path(data_dir, style.id).write_text(content, encoding="utf-8")


def delete_style(data_dir: Path, style_id: str) -> bool:
    path = _style_path(data_dir, style_id)
    if path.is_file():
        path.unlink()
        return True
    return False


def export_style(style: StyleTemplate, fmt: str = "yaml") -> tuple[str, str]:
    if fmt == "json":
        return style.model_dump_json(indent=2), "application/json"
    return yaml.safe_dump(
        style.model_dump(), allow_unicode=True, sort_keys=False
    ), "application/yaml"


def style_as_dict(style: StyleTemplate) -> dict[str, Any]:
    return style.model_dump()
