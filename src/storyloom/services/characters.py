"""Character profile persistence, LLM extraction, and prompt references."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any

from storyloom.db import Database, utcnow
from storyloom.promptlab.json_repair import repair_json

CHARACTER_FIELDS: tuple[str, ...] = (
    "name",
    "aliases",
    "role",
    "summary",
    "appearance",
    "personality",
    "background",
    "relationships",
    "voice",
    "notes",
)

FIELD_LIMITS: dict[str, int] = {
    "name": 120,
    "aliases": 300,
    "role": 200,
    "summary": 8000,
    "appearance": 8000,
    "personality": 8000,
    "background": 8000,
    "relationships": 8000,
    "voice": 4000,
    "notes": 4000,
}

CHARACTER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["characters"],
    "properties": {
        "characters": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["name"],
                "properties": {
                    "name": {"type": "string"},
                    "aliases": {"type": "string"},
                    "role": {"type": "string"},
                    "summary": {"type": "string"},
                    "appearance": {"type": "string"},
                    "personality": {"type": "string"},
                    "background": {"type": "string"},
                    "relationships": {"type": "string"},
                    "voice": {"type": "string"},
                    "notes": {"type": "string"},
                },
            },
        }
    },
}

_ALIAS_SPLIT = re.compile("[,;\uff0c\u3001\uff1b]+")
_FIELD_LABELS: tuple[tuple[str, str], ...] = (
    ("aliases", "Aliases"),
    ("role", "Role"),
    ("summary", "Summary"),
    ("appearance", "Appearance"),
    ("personality", "Personality"),
    ("background", "Background"),
    ("relationships", "Relationships"),
    ("voice", "Voice"),
    ("notes", "Notes"),
)


def _coerce_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple, set)):
        return ", ".join(str(item).strip() for item in value if str(item).strip())
    if isinstance(value, dict):
        return ", ".join(f"{key}: {item}" for key, item in value.items())
    return str(value)


def _truncate(value: str, limit: int) -> str:
    return value.strip()[:limit].strip()


def _clean_full(data: Mapping[str, Any]) -> dict[str, str]:
    cleaned: dict[str, str] = {}
    for field in CHARACTER_FIELDS:
        value = _coerce_text(data.get(field, "")).strip()
        if len(value) > FIELD_LIMITS[field]:
            raise ValueError(f"{field}: exceeds the {FIELD_LIMITS[field]}-character limit")
        cleaned[field] = value
    if not cleaned["name"]:
        raise ValueError("name: a character name is required")
    return cleaned


def _clean_partial(data: Mapping[str, Any]) -> dict[str, str]:
    cleaned: dict[str, str] = {}
    for field in CHARACTER_FIELDS:
        if field not in data:
            continue
        value = _coerce_text(data.get(field, "")).strip()
        if len(value) > FIELD_LIMITS[field]:
            raise ValueError(f"{field}: exceeds the {FIELD_LIMITS[field]}-character limit")
        cleaned[field] = value
    if "name" in cleaned and not cleaned["name"]:
        raise ValueError("name: a character name is required")
    return cleaned


def _article_value(data: Mapping[str, Any]) -> int | None:
    raw = data.get("article_id")
    if raw is None or raw == "":
        return None
    if isinstance(raw, bool) or not isinstance(raw, int):
        try:
            return int(str(raw).strip())
        except (TypeError, ValueError) as exc:
            raise ValueError("article_id: must be an integer article id") from exc
    return raw


def characters_messages(text: str) -> list[dict[str, str]]:
    """Build the extraction prompt. Keep the literal quoted key for demo detection."""
    stripped = text.strip()
    if not stripped:
        raise ValueError("No article text was provided for character extraction.")
    instruction = (
        "Read the story text below and identify the main named characters, most important "
        "first, at most 20. Do not summarize the plot. Keep every field short and concrete, "
        "at most two sentences. Return ONLY one JSON object with the key "
        '"characters": an array of objects. Each object has the string fields '
        '"name", "aliases", "role", "summary", "appearance", "personality", '
        '"background", "relationships", "voice", and "notes". '
        '"aliases" must be a comma-separated string of other names used for the '
        "character. Use empty strings for details the text does not mention; never "
        "invent facts."
    )
    return [
        {
            "role": "system",
            "content": (
                "You are a meticulous story editor who extracts character profiles. "
                "Output only a single JSON object and never add commentary or markdown."
            ),
        },
        {"role": "user", "content": f"{instruction}\n\nStory text:\n{stripped}"},
    ]


def article_text(article: Mapping[str, Any]) -> str:
    """Return the article body plus every chapter body as one extractable text."""
    parts = [str(article.get("content") or "")]
    chapters = article.get("chapters") or []
    if isinstance(chapters, (list, tuple)):
        for chapter in chapters:
            if isinstance(chapter, Mapping):
                parts.append(str(chapter.get("content") or ""))
    return "\n\n".join(part for part in parts if part.strip()).strip()


async def extract_characters(provider: Any, text: str) -> list[dict[str, str]]:
    """Call the configured LLM and return cleaned character profile dictionaries."""
    messages = characters_messages(text)
    result = await provider.chat(messages, stream=False)
    if isinstance(result, str):
        raw = result
    else:
        chunks: list[str] = []
        async for token in result:
            chunks.append(str(token))
        raw = "".join(chunks)
    data = repair_json(raw)
    items = data.get("characters")
    if not isinstance(items, list):
        raise ValueError("The model response must contain a characters list.")
    characters: list[dict[str, str]] = []
    for item in items[:200]:
        if not isinstance(item, dict):
            continue
        cleaned = {
            field: _truncate(_coerce_text(item.get(field, "")), FIELD_LIMITS[field])
            for field in CHARACTER_FIELDS
        }
        if cleaned["name"]:
            characters.append(cleaned)
    return characters


def character_context(characters: list[dict[str, Any]] | None) -> str:
    """Render compact profile blocks for prompt injection; empty text when none."""
    blocks: list[str] = []
    for character in characters or []:
        if not isinstance(character, Mapping):
            continue
        name = _coerce_text(character.get("name", "")).strip()
        if not name:
            continue
        lines = [f"[Character] {name}"]
        for field, label in _FIELD_LABELS:
            value = _coerce_text(character.get(field, "")).strip()
            if value:
                lines.append(f"{label}: {value}")
        blocks.append("\n".join(lines))
    if not blocks:
        return ""
    return (
        "Character profiles (keep consistent with these details; do not invent "
        "contradictions):\n\n" + "\n\n".join(blocks)
    )


def resolve_mentions(text: str, characters: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Return characters referenced by @name or @alias, longest name first."""
    if not text or not characters:
        return []
    haystack = text.casefold()
    candidates: list[tuple[str, dict[str, Any]]] = []
    seen_aliases: set[str] = set()
    for character in characters:
        if not isinstance(character, Mapping):
            continue
        name = _coerce_text(character.get("name", "")).strip()
        if not name:
            continue
        aliases = [name, *_ALIAS_SPLIT.split(_coerce_text(character.get("aliases", "")))]
        for alias in aliases:
            alias_lower = alias.strip().casefold()
            if not alias_lower or alias_lower in seen_aliases:
                continue
            seen_aliases.add(alias_lower)
            candidates.append((alias_lower, dict(character)))
    candidates.sort(key=lambda item: len(item[0]), reverse=True)
    results: list[dict[str, Any]] = []
    seen_characters: set[str] = set()
    index = haystack.find("@")
    while index >= 0:
        start = index + 1
        for alias_lower, character in candidates:
            if not haystack.startswith(alias_lower, start):
                continue
            end = start + len(alias_lower)
            if end < len(haystack) and re.match(r"[A-Za-z0-9_]", haystack[end]):
                continue
            key = str(character.get("id") or character.get("name", "")).casefold()
            if key not in seen_characters:
                seen_characters.add(key)
                results.append(character)
            index = haystack.find("@", end)
            break
        else:
            index = haystack.find("@", index + 1)
    return results


class CharacterService:
    def __init__(self, database: Database):
        self.db = database

    def list(self, query: str = "") -> list[dict[str, Any]]:
        if query:
            pattern = f"%{query}%"
            return self.db.fetch_all(
                "SELECT * FROM characters WHERE name LIKE ? OR aliases LIKE ? "
                "OR role LIKE ? OR summary LIKE ? ORDER BY updated_at DESC, id DESC",
                (pattern, pattern, pattern, pattern),
            )
        return self.db.fetch_all("SELECT * FROM characters ORDER BY updated_at DESC, id DESC")

    def get(self, character_id: int) -> dict[str, Any] | None:
        return self.db.fetch_one("SELECT * FROM characters WHERE id = ?", (character_id,))

    def count(self) -> int:
        row = self.db.fetch_one("SELECT COUNT(*) AS total FROM characters")
        return int(row["total"]) if row else 0

    def _insert(
        self,
        fields: Mapping[str, str],
        *,
        article_id: int | None,
        source: str,
        now: str,
    ) -> int:
        return self.db.execute(
            "INSERT INTO characters(article_id, name, aliases, role, summary, appearance, "
            "personality, background, relationships, voice, notes, source, created_at, "
            "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                article_id,
                fields["name"],
                fields["aliases"],
                fields["role"],
                fields["summary"],
                fields["appearance"],
                fields["personality"],
                fields["background"],
                fields["relationships"],
                fields["voice"],
                fields["notes"],
                source,
                now,
                now,
            ),
        )

    def create(self, data: Mapping[str, Any]) -> dict[str, Any]:
        fields = _clean_full(data)
        source = "ai" if str(data.get("source", "")).lower() == "ai" else "manual"
        character_id = self._insert(
            fields, article_id=_article_value(data), source=source, now=utcnow()
        )
        record = self.get(character_id)
        if record is None:  # pragma: no cover - defensive
            raise RuntimeError("The character could not be created.")
        return record

    def update(self, character_id: int, data: Mapping[str, Any]) -> dict[str, Any] | None:
        current = self.get(character_id)
        if not current:
            return None
        values = _clean_partial(data)
        assignments: list[str] = []
        parameters: list[Any] = []
        for field, value in values.items():
            assignments.append(f"{field} = ?")
            parameters.append(value)
        if "article_id" in data:
            assignments.append("article_id = ?")
            parameters.append(_article_value(data))
        source = str(data.get("source", "")).lower()
        if source in {"ai", "manual"}:
            assignments.append("source = ?")
            parameters.append(source)
        if assignments:
            assignments.append("updated_at = ?")
            parameters.append(utcnow())
            parameters.append(character_id)
            self.db.execute(
                f"UPDATE characters SET {', '.join(assignments)} WHERE id = ?",
                tuple(parameters),
            )
        return self.get(character_id)

    def delete(self, character_id: int) -> bool:
        with self.db.transaction() as connection:
            cursor = connection.execute("DELETE FROM characters WHERE id = ?", (character_id,))
            return cursor.rowcount > 0

    def import_extracted(
        self, items: list[dict[str, Any]], article_id: int | None = None
    ) -> list[dict[str, Any]]:
        saved: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, Mapping):
                continue
            try:
                fields = _clean_full(item)
            except ValueError:
                truncated = {
                    field: _truncate(_coerce_text(item.get(field, "")), FIELD_LIMITS[field])
                    for field in CHARACTER_FIELDS
                }
                if not truncated["name"]:
                    continue
                fields = truncated
            existing = self.db.fetch_one(
                "SELECT * FROM characters WHERE name = ? COLLATE NOCASE", (fields["name"],)
            )
            if existing:
                updates = {
                    field: value for field, value in fields.items() if value and field != "name"
                }
                updates["source"] = "ai"
                if article_id is not None and existing["article_id"] is None:
                    updates["article_id"] = article_id
                record = self.update(existing["id"], updates)
                if record:
                    saved.append(record)
            else:
                now = utcnow()
                character_id = self._insert(fields, article_id=article_id, source="ai", now=now)
                record = self.get(character_id)
                if record:
                    saved.append(record)
        return saved

    async def extract_articles(
        self,
        provider: Any,
        articles: list[dict[str, Any]],
        progress: Callable[[int, int, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Extract and merge profiles from several articles, isolating each failure."""
        outcomes: list[dict[str, Any]] = []
        saved_by_id: dict[int, dict[str, Any]] = {}
        total = len(articles)
        for position, article in enumerate(articles, 1):
            article_id = int(article["id"])
            outcome: dict[str, Any] = {
                "article_id": article_id,
                "title": str(article.get("title") or ""),
                "names": [],
                "error": "",
            }
            text = article_text(article)
            if not text:
                outcome["error"] = "This article has no text to analyze."
            else:
                try:
                    items = await extract_characters(provider, text)
                    saved = self.import_extracted(items, article_id)
                except Exception as exc:
                    outcome["error"] = str(exc) or exc.__class__.__name__
                else:
                    outcome["names"] = [item["name"] for item in saved]
                    for item in saved:
                        saved_by_id[int(item["id"])] = item
            outcomes.append(outcome)
            if progress is not None:
                progress(position, total, outcome)
        failed = sum(1 for outcome in outcomes if outcome["error"])
        return {
            "items": list(saved_by_id.values()),
            "articles": outcomes,
            "articles_total": total,
            "articles_failed": failed,
        }
