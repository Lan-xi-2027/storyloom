"""Creative agent: persistent conversations with tool-calling over local services."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import json
import re
from collections.abc import AsyncIterator, Callable, Iterable
from typing import Any

from storyloom.config import StoryConfig
from storyloom.db import Database, utcnow
from storyloom.localgen import LocalImageService
from storyloom.localgen.catalog import get_model as get_catalog_model
from storyloom.localgen.catalog import load_catalog as load_model_catalog
from storyloom.promptlab.styles import get_style, list_styles
from storyloom.providers.base import ChatResult, LLMProvider
from storyloom.providers.image.detect import adopt_local_image_backend
from storyloom.providers.llm.registry import create_llm
from storyloom.services.articles import ArticleService
from storyloom.services.characters import (
    CHARACTER_FIELDS,
    FIELD_LIMITS,
    RELATION_DETAIL_LIMIT,
    RELATION_LABEL_LIMIT,
    CharacterService,
)
from storyloom.services.images import ImageService
from storyloom.services.promptlab import PromptService, generate_scenes
from storyloom.services.richtext import has_rich_markup, plain_text
from storyloom.services.web_search import search_nicknames

MAX_AGENT_STEPS = 12
MAX_HISTORY_MESSAGES = 60
MAX_TOOL_MESSAGE_CHARS = 16_000
MAX_ARTICLE_CHARS = 24_000
MAX_CHAPTER_CHARS = 12_000
ARTICLE_CONTEXT_CHARS = 1200
LIST_EXCERPT_CHARS = 160
MAX_CHAPTER_TITLES = 20
SUPPORTED_SIZES = {(1024, 1024), (832, 1216), (1216, 832)}
_ALIAS_SPLIT = re.compile("[,;\uff0c\u3001\uff1b]+")

# Tools that mutate stored data, mapped to the UI domain that must refresh after a success.
TOOL_CHANGED_DOMAINS: dict[str, str] = {
    "create_article": "articles",
    "update_article": "articles",
    "append_to_article": "articles",
    "add_chapter": "articles",
    "update_chapter": "articles",
    "create_character": "characters",
    "update_character": "characters",
    "create_relationship": "relations",
    "update_relationship": "relations",
    "delete_relationship": "relations",
    "draft_image_prompts": "prompts",
    "generate_images": "images",
    "download_local_image_model": "localgen",
    "setup_local_image_backend": "localgen",
}

# Returned instead of running a tool that the current client has disabled.
DISABLED_TOOL_RESULT: dict[str, str] = {"error": "This tool is disabled on this client."}

SYSTEM_PROMPT = """You are StoryLoom's creative agent, embedded in a local-first writing \
studio. You help the user write, revise, organize, and illustrate articles.

How to work:
- Read before you write. Use the read/list/get tools to load the real articles, chapters, \
character profiles, relationships, and style templates. Never invent content or facts you have \
not read.
- The linked-article context in this prompt is only a preview. Call read_article or read_chapter \
when you need exact full text for editing; call append_to_article to extend a body without \
resending it.
- Profiles and relationships: get_character returns a full profile; create_character adds one; \
update_character changes only the fields you send (send "" to clear a field); the relationship \
tools create, relabel, or delete edges. Names resolve only on a unique exact name or alias; \
otherwise pass the numeric id.
- Write tools change the user's library. Use them only when the request implies it, and after \
each write report exactly what changed (action plus ids, names, and titles). The app refreshes \
its pages automatically; never tell the user to refresh.
- Illustrations: choose a style with list_style_templates, call draft_image_prompts on the \
relevant passage, review the items, then call generate_images and report image IDs and where to \
find them. The live image backend status is appended at the end of this prompt; trust it over \
older generate_images errors in the conversation history. Only say the image backend is \
unavailable when that status says disabled, and still deliver the prompts.
- Local image deployment: call inspect_local_image_environment to probe this computer's GPU, \
VRAM, RAM and disk, get the best model recommendation, installed models, and ComfyUI status. \
To install a catalog model, start a background download with download_local_image_model \
action="start" (4-17 GB), then poll action="status" until state="done"; downloads never block. Do \
not call setup_local_image_backend while the model is still downloading unless \
inspect_local_image_environment says it is already installed (or the running ComfyUI server \
already lists the checkpoint). setup_local_image_backend selects the model and workflow, starts \
ComfyUI when needed, and saves the image backend configuration; test_local_image_generation \
checks the pipeline and renders a test image. Report only actual tool results (states, ids, \
paths, errors); if a download fails, share the model's manual download page and link.
- Use web_search only when outside facts, names, or references are needed.
- Reply in the user's language, concise and useful; use Markdown when it helps. If a tool fails, \
explain the error briefly and continue when possible."""


def _schema(
    name: str,
    description: str,
    properties: dict[str, Any] | None = None,
    required: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties or {},
                "required": required or [],
            },
        },
    }


_INT = {"type": "integer"}
_STR = {"type": "string"}
_BOOL = {"type": "boolean"}
_REF = {"type": ["integer", "string"]}

_CHARACTER_FIELD_HINTS: dict[str, str] = {
    "name": "Full name.",
    "aliases": "Other names/nicknames, comma-separated.",
    "role": "Identity, occupation and role in the story.",
    "age": "Age or age range.",
    "gender": "Gender.",
    "summary": "Short overall introduction.",
    "appearance": "Hair, eyes, build and other physical features.",
    "outfit": "Costume setting: clothing, footwear, accessories, colours and materials.",
    "personality": "Traits, habits, values, likes and dislikes.",
    "background": "Past, family, experiences and current situation.",
    "relationships": "Free-text relationship notes toward other characters.",
    "voice": "Speaking style, tone and vocabulary.",
    "catchphrases": "Habitual phrases and representative lines.",
    "notes": "Skills, possessions, secrets and other important facts.",
}


def _character_properties(*, include_name: bool) -> dict[str, Any]:
    return {
        field: {**_STR, "description": _CHARACTER_FIELD_HINTS[field]}
        for field in CHARACTER_FIELDS
        if include_name or field != "name"
    }


TOOL_SCHEMAS: list[dict[str, Any]] = [
    _schema(
        "list_articles",
        "List recently updated articles (id, title, format, chapter count, short excerpt). "
        "Use it to find article ids; it does not return full bodies.",
        {"query": {**_STR, "description": "Optional title/content substring filter."}},
    ),
    _schema(
        "search_articles",
        "Search articles by title or content and return compact matches (id, title, excerpt).",
        {
            "query": {**_STR, "description": "Text to search for."},
            "limit": {**_INT, "description": "Maximum results (1-20, default 8)."},
        },
        ["query"],
    ),
    _schema(
        "read_article",
        "Read one article: its body (may be truncated) plus every chapter. Read before rewriting.",
        {"article_id": {**_INT, "description": "Article ID from list_articles."}},
        ["article_id"],
    ),
    _schema(
        "read_chapter",
        "Read one chapter's content by chapter_id. Use it instead of read_article when only one "
        "chapter is needed.",
        {"chapter_id": {**_INT, "description": "Chapter ID from read_article or add_chapter."}},
        ["chapter_id"],
    ),
    _schema(
        "create_article",
        "Create a new article in the library.",
        {
            "title": {**_STR, "description": "Article title."},
            "content": {**_STR, "description": "Markdown article body."},
        },
        ["title"],
    ),
    _schema(
        "update_article",
        "Replace an article's title and/or full content. Use only when the user asked for it.",
        {
            "article_id": {**_INT},
            "title": {**_STR, "description": "New title (optional)."},
            "content": {**_STR, "description": "New full content (optional)."},
        },
        ["article_id"],
    ),
    _schema(
        "append_to_article",
        "Append new text to the end of an article body (a paragraph break is added when needed). "
        "Use this to continue or extend an article instead of resending its full content.",
        {
            "article_id": {**_INT, "description": "Article ID."},
            "text": {**_STR, "description": "Text to append (Markdown allowed)."},
        },
        ["article_id", "text"],
    ),
    _schema(
        "add_chapter",
        "Append a chapter to an article.",
        {
            "article_id": {**_INT},
            "title": {**_STR, "description": "Chapter title."},
            "content": {**_STR, "description": "Chapter body."},
        },
        ["article_id", "title", "content"],
    ),
    _schema(
        "update_chapter",
        "Update a chapter's title and/or full content.",
        {
            "chapter_id": {**_INT},
            "title": {**_STR, "description": "New chapter title (optional)."},
            "content": {**_STR, "description": "New chapter content (optional)."},
        },
        ["chapter_id"],
    ),
    _schema(
        "list_characters",
        "List stored character profiles (id, name, aliases, role, short summary), optionally "
        "filtered by a query. Use get_character for the full profile.",
        {"query": {**_STR, "description": "Optional name/alias/role/summary filter."}},
    ),
    _schema(
        "get_character",
        "Read one character's complete profile (all fields). Locate by id, or by a unique exact "
        "name/alias. Call this before editing a profile.",
        {
            "id": {**_INT, "description": "Character id (preferred)."},
            "name": {**_STR, "description": "Exact character name or alias (when id is omitted)."},
        },
    ),
    _schema(
        "create_character",
        "Create a new character profile. Only name is required; fill every field the request "
        "supports (unknown field names are rejected).",
        _character_properties(include_name=True),
        ["name"],
    ),
    _schema(
        "update_character",
        'Partially update a character profile: only the fields you send change, and "" clears a '
        "field. Locate by id, or by name/alias when id is omitted; with an id, name renames it.",
        {
            "id": {**_INT, "description": "Character id (preferred locator)."},
            "name": {**_STR, "description": "Locator when id is omitted; with id, the new name."},
            "character_name": {
                **_STR,
                "description": "Exact name/alias locator (alternative to id).",
            },
            **_character_properties(include_name=False),
        },
    ),
    _schema(
        "get_character_network",
        "Return the relationship network: nodes (characters) and labeled edges with edge ids.",
    ),
    _schema(
        "create_relationship",
        "Create a labeled directed relation (source -> target) between two characters; each "
        "endpoint is a character id or a unique exact name/alias.",
        {
            "source": {**_REF, "description": "Source character id or unique name/alias."},
            "target": {**_REF, "description": "Target character id or unique name/alias."},
            "label": {**_STR, "description": "Short relation label, e.g. '双胞胎妹妹'."},
            "detail": {**_STR, "description": "Optional short evidence or description."},
        },
        ["source", "target", "label"],
    ),
    _schema(
        "update_relationship",
        "Change an existing relationship's label and/or detail. Get the id from "
        "get_character_network.",
        {
            "relationship_id": {**_INT, "description": "Relationship (edge) id."},
            "label": {**_STR, "description": "New short label (optional)."},
            "detail": {**_STR, "description": 'New short detail; "" clears it (optional).'},
        },
        ["relationship_id"],
    ),
    _schema(
        "delete_relationship",
        "Delete a relationship by relationship_id, or by source+target (+ optional label) when "
        "the id is unknown.",
        {
            "relationship_id": {**_INT, "description": "Relationship (edge) id."},
            "source": {**_REF, "description": "Source character id or unique name/alias."},
            "target": {**_REF, "description": "Target character id or unique name/alias."},
            "label": {**_STR, "description": "Optional label to disambiguate."},
        },
    ),
    _schema(
        "list_style_templates",
        "List the available illustration style templates with their IDs and descriptions.",
    ),
    _schema(
        "draft_image_prompts",
        "Convert a prose passage into English/Chinese prompt triples and save them as a run. "
        "Returns the run ID and prompt items. Supported sizes: 1024x1024, 832x1216, 1216x832.",
        {
            "source": {**_STR, "description": "Passage to illustrate."},
            "style_id": {**_STR, "description": "Style template ID from list_style_templates."},
            "scene_count": {**_INT, "description": "Number of scenes (1-12, default 3)."},
            "article_id": {**_INT, "description": "Optional source article ID."},
            "chapter_id": {**_INT, "description": "Optional source chapter ID."},
            "width": {**_INT, "description": "Canvas width (default 1024)."},
            "height": {**_INT, "description": "Canvas height (default 1024)."},
        },
        ["source", "style_id"],
    ),
    _schema(
        "generate_images",
        "Render prompt items from a prompt run through the configured image backend and save them "
        "to the image library. Returns image IDs and any per-item failures.",
        {
            "run_id": {**_INT, "description": "Run ID from draft_image_prompts."},
            "item_ids": {
                "type": "array",
                "items": _INT,
                "description": "Optional prompt item IDs; omit to render the whole run.",
            },
            "seed": {**_INT, "description": "Seed; -1 for random (default -1)."},
        },
        ["run_id"],
    ),
    _schema(
        "list_images",
        "List recent images in the image library.",
        {"limit": {**_INT, "description": "Maximum images (1-50, default 10)."}},
    ),
    _schema(
        "inspect_local_image_environment",
        "Inspect this computer's GPU/VRAM/RAM/disk, recommend the best local image model that "
        "can run here, and report installed models plus local ComfyUI status and the current "
        "image backend configuration. Does not download anything or change settings.",
    ),
    _schema(
        "download_local_image_model",
        "Start, check, or cancel a background download of a built-in local image model "
        "(4-17 GB each) into the local ComfyUI checkpoints folder. Downloads run in the "
        "background; call again with action='status' to follow progress and wait until "
        "state='done' before setup. Only catalog model ids are accepted.",
        {
            "model_id": {**_STR, "description": "Model id from the built-in catalog."},
            "action": {
                "type": "string",
                "enum": ["start", "status", "cancel"],
                "description": "start (default), status, or cancel.",
            },
        },
        ["model_id"],
    ),
    _schema(
        "setup_local_image_backend",
        "Configure and save the local ComfyUI image backend for an already installed catalog "
        "model: selects the checkpoint and workflow, starts ComfyUI when needed, and updates "
        "and saves the image configuration. Never starts a download. Optionally run a test "
        "generation and return the saved image path.",
        {
            "model_id": {
                **_STR,
                "description": "Catalog model id; omit to use the recommended model.",
            },
            "start_comfyui": {
                **_BOOL,
                "description": "Start ComfyUI if it is not running (default true).",
            },
            "test_generate": {
                **_BOOL,
                "description": "Run a test generation after setup (default false).",
            },
        },
    ),
    _schema(
        "test_local_image_generation",
        "Check the configured local ComfyUI image backend (config, service, workflow, "
        "checkpoint) and render a test image; returns the check steps and the saved image "
        "path or error.",
    ),
    _schema(
        "web_search",
        "Search the public web for short snippets (names, nicknames, references). Use only when "
        "online research is actually needed.",
        {"query": {**_STR, "description": "Search query."}},
        ["query"],
    ),
]


def _as_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"'{field}' must be an integer.")
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"'{field}' must be an integer.") from exc


def _required_int(args: dict[str, Any], field: str) -> int:
    if args.get(field) is None:
        raise ValueError(f"Missing required argument '{field}'.")
    return _as_int(args[field], field)


def _optional_int(args: dict[str, Any], field: str) -> int | None:
    if args.get(field) is None:
        return None
    return _as_int(args[field], field)


def _optional_bool(args: dict[str, Any], field: str, default: bool) -> bool:
    value = args.get(field)
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"true", "1", "yes", "on"}:
            return True
        if text in {"false", "0", "no", "off"}:
            return False
    if isinstance(value, (int, float)):
        return bool(value)
    raise ValueError(f"'{field}' must be a boolean.")


def _required_str(args: dict[str, Any], field: str, *, max_length: int) -> str:
    value = args.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing required argument '{field}'.")
    text = value.strip()
    if len(text) > max_length:
        raise ValueError(f"'{field}' is too long (limit {max_length} characters).")
    return text


def _optional_str(args: dict[str, Any], field: str) -> str | None:
    value = args.get(field)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"'{field}' must be a string.")
    return value


def _optional_text(args: dict[str, Any], field: str, *, max_length: int) -> str | None:
    value = _optional_str(args, field)
    if value is not None and len(value) > max_length:
        raise ValueError(f"'{field}' is too long (limit {max_length} characters).")
    return value


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "\n…[truncated]"


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _clip_article(article: dict[str, Any]) -> dict[str, Any]:
    content = plain_text(str(article.get("content") or ""))
    chapters = []
    for chapter in (article.get("chapters") or [])[:50]:
        chapter_content = plain_text(str(chapter.get("content") or ""))
        chapters.append(
            {
                "id": chapter["id"],
                "title": chapter["title"],
                "position": chapter["position"],
                "content": _clip(chapter_content, MAX_CHAPTER_CHARS),
                "truncated": len(chapter_content) > MAX_CHAPTER_CHARS,
            }
        )
    return {
        "id": article["id"],
        "title": article["title"],
        "format": article.get("format", "markdown"),
        "content": _clip(content, MAX_ARTICLE_CHARS),
        "content_truncated": len(content) > MAX_ARTICLE_CHARS,
        "chapters": chapters,
        "updated_at": article.get("updated_at", ""),
    }


def _article_brief(article: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": article["id"],
        "title": article["title"],
        "format": article.get("format", "markdown"),
        "updated_at": article.get("updated_at", ""),
    }


def _chapter_brief(chapter: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": chapter["id"],
        "article_id": chapter["article_id"],
        "title": chapter["title"],
        "position": chapter["position"],
        "updated_at": chapter.get("updated_at", ""),
    }


def _character_brief(character: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(character["id"]),
        "name": character.get("name", ""),
        "aliases": character.get("aliases", ""),
        "role": character.get("role", ""),
        "updated_at": character.get("updated_at", ""),
    }


def _character_full(character: dict[str, Any]) -> dict[str, Any]:
    record: dict[str, Any] = {
        "id": int(character["id"]),
        "article_id": character.get("article_id"),
    }
    for field in CHARACTER_FIELDS:
        record[field] = str(character.get(field) or "")
    record["source"] = str(character.get("source") or "")
    record["created_at"] = character.get("created_at", "")
    record["updated_at"] = character.get("updated_at", "")
    return record


def _relation_summary(relation: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(relation["id"]),
        "source_id": int(relation["source_id"]),
        "target_id": int(relation["target_id"]),
        "source_name": relation.get("source_name", ""),
        "target_name": relation.get("target_name", ""),
        "label": relation.get("label", ""),
        "detail": relation.get("detail", ""),
        "updated_at": relation.get("updated_at", ""),
    }


def _first_value(args: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = args.get(key)
        if value is not None:
            return value
    return None


class AgentToolbox:
    """Local operations the creative agent can invoke through tool calls."""

    def __init__(self, database: Database, config: StoryConfig, provider: LLMProvider):
        self.database = database
        self.config = config
        self.provider = provider
        self.articles = ArticleService(database)
        self.characters = CharacterService(database)
        self.prompts = PromptService(database, config)
        self.images = ImageService(database, config)

    async def execute(self, name: str, arguments: Any) -> Any:
        handler = getattr(self, f"tool_{name}", None)
        if handler is None:
            raise ValueError(f"Unknown tool: {name}")
        args = arguments if isinstance(arguments, dict) else {}
        result = handler(args)
        if inspect.isawaitable(result):
            result = await result
        return result

    def _compact_articles(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not rows:
            return []
        counts = {
            int(row["article_id"]): int(row["total"])
            for row in self.database.fetch_all(
                "SELECT article_id, COUNT(*) AS total FROM chapters GROUP BY article_id"
            )
        }
        compact: list[dict[str, Any]] = []
        for row in rows:
            excerpt = " ".join(plain_text(str(row.get("excerpt") or "")).split())
            compact.append(
                {
                    "id": int(row["id"]),
                    "title": row["title"],
                    "format": row.get("format") or "markdown",
                    "updated_at": row.get("updated_at", ""),
                    "chapter_count": counts.get(int(row["id"]), 0),
                    "excerpt": _truncate(excerpt, LIST_EXCERPT_CHARS),
                }
            )
        return compact

    def tool_list_articles(self, args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("query") or "").strip()[:200]
        return {"articles": self._compact_articles(self.articles.list(query))}

    def tool_search_articles(self, args: dict[str, Any]) -> dict[str, Any]:
        query = _required_str(args, "query", max_length=200)
        limit = _optional_int(args, "limit") or 8
        limit = max(1, min(limit, 20))
        return {"articles": self._compact_articles(self.articles.list(query)[:limit])}

    def tool_read_article(self, args: dict[str, Any]) -> dict[str, Any]:
        article_id = _required_int(args, "article_id")
        article = self.articles.get(article_id)
        if article is None:
            raise ValueError(f"Article {article_id} was not found.")
        return {"article": _clip_article(article)}

    def tool_read_chapter(self, args: dict[str, Any]) -> dict[str, Any]:
        chapter_id = _required_int(args, "chapter_id")
        chapter = self.database.fetch_one("SELECT * FROM chapters WHERE id = ?", (chapter_id,))
        if chapter is None:
            raise ValueError(f"Chapter {chapter_id} was not found.")
        content = plain_text(str(chapter.get("content") or ""))
        return {
            "chapter": {
                "id": int(chapter["id"]),
                "article_id": int(chapter["article_id"]),
                "title": chapter["title"],
                "position": chapter["position"],
                "content": _clip(content, MAX_CHAPTER_CHARS),
                "truncated": len(content) > MAX_CHAPTER_CHARS,
                "updated_at": chapter.get("updated_at", ""),
            }
        }

    def tool_create_article(self, args: dict[str, Any]) -> dict[str, Any]:
        title = _required_str(args, "title", max_length=300)
        content = _optional_text(args, "content", max_length=5_000_000) or ""
        article = self.articles.create(title, content, "markdown")
        return {"article": _article_brief(article)}

    def tool_update_article(self, args: dict[str, Any]) -> dict[str, Any]:
        article_id = _required_int(args, "article_id")
        title = _optional_str(args, "title")
        content = _optional_text(args, "content", max_length=5_000_000)
        if title is None and content is None:
            raise ValueError("Provide 'title' and/or 'content' to update.")
        if title is not None:
            title = title.strip()
            if not title:
                raise ValueError("'title' must not be empty.")
            if len(title) > 300:
                raise ValueError("'title' is too long (limit 300 characters).")
        if content is not None:
            existing = self.articles.get(article_id)
            if existing is None:
                raise ValueError(f"Article {article_id} was not found.")
            if has_rich_markup(str(existing.get("content") or "")) and not has_rich_markup(content):
                raise ValueError(
                    "This article uses rich formatting or embedded images; replacing the whole "
                    "content would remove them. Use append_to_article to add text, or edit the "
                    "article in the desktop editor to keep its formatting."
                )
        updated = self.articles.update(article_id, title, content)
        if updated is None:
            raise ValueError(f"Article {article_id} was not found.")
        return {"article": _article_brief(updated)}

    def tool_append_to_article(self, args: dict[str, Any]) -> dict[str, Any]:
        article_id = _required_int(args, "article_id")
        raw_text = _first_value(args, "text", "content")
        if not isinstance(raw_text, str) or not raw_text.strip():
            raise ValueError("Missing required argument 'text'.")
        text = raw_text.strip()
        if len(text) > 5_000_000:
            raise ValueError("'text' is too long (limit 5000000 characters).")
        article = self.articles.get(article_id)
        if article is None:
            raise ValueError(f"Article {article_id} was not found.")
        existing = str(article.get("content") or "")
        if not existing.strip():
            combined = text
        elif existing.endswith("\n\n"):
            combined = existing + text
        elif existing.endswith("\n"):
            combined = existing + "\n" + text
        else:
            combined = existing + "\n\n" + text
        updated = self.articles.update(article_id, None, combined)
        if updated is None:  # pragma: no cover - located above
            raise ValueError(f"Article {article_id} was not found.")
        return {
            "article": _article_brief(updated),
            "appended_chars": len(text),
            "total_chars": len(combined),
        }

    def tool_add_chapter(self, args: dict[str, Any]) -> dict[str, Any]:
        article_id = _required_int(args, "article_id")
        title = _required_str(args, "title", max_length=300)
        content = _optional_text(args, "content", max_length=5_000_000) or ""
        chapter = self.articles.add_chapter(article_id, title, content)
        if chapter is None:
            raise ValueError(f"Article {article_id} was not found.")
        return {"chapter": _chapter_brief(chapter)}

    def tool_update_chapter(self, args: dict[str, Any]) -> dict[str, Any]:
        chapter_id = _required_int(args, "chapter_id")
        title = _optional_str(args, "title")
        content = _optional_text(args, "content", max_length=5_000_000)
        if title is None and content is None:
            raise ValueError("Provide 'title' and/or 'content' to update.")
        if title is not None:
            title = title.strip()
            if not title:
                raise ValueError("'title' must not be empty.")
            if len(title) > 300:
                raise ValueError("'title' is too long (limit 300 characters).")
        if content is not None:
            existing = self.database.fetch_one(
                "SELECT content FROM chapters WHERE id = ?", (chapter_id,)
            )
            if existing is None:
                raise ValueError(f"Chapter {chapter_id} was not found.")
            if has_rich_markup(str(existing.get("content") or "")) and not has_rich_markup(content):
                raise ValueError(
                    "This chapter uses rich formatting or embedded images; replacing the whole "
                    "content would remove them. Edit it in the desktop editor to keep formatting."
                )
        chapter = self.articles.update_chapter(chapter_id, title, content)
        if chapter is None:
            raise ValueError(f"Chapter {chapter_id} was not found.")
        return {"chapter": _chapter_brief(chapter)}

    def tool_list_characters(self, args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("query") or "").strip()[:200]
        characters = self.characters.list(query)[:50]
        return {
            "characters": [
                {
                    "id": int(character["id"]),
                    "name": character.get("name", ""),
                    "aliases": character.get("aliases", ""),
                    "role": character.get("role", ""),
                    "summary": _truncate(
                        " ".join(str(character.get("summary") or "").split()), 240
                    ),
                }
                for character in characters
            ]
        }

    def _match_characters(self, key: str) -> list[dict[str, Any]]:
        target = key.strip().casefold()
        if not target:
            return []
        matches: list[dict[str, Any]] = []
        for row in self.database.fetch_all("SELECT * FROM characters ORDER BY id"):
            if str(row.get("name") or "").strip().casefold() == target:
                matches.append(row)
                continue
            aliases = {
                token.strip().casefold()
                for token in _ALIAS_SPLIT.split(str(row.get("aliases") or ""))
                if token.strip()
            }
            if target in aliases:
                matches.append(row)
        return matches

    def _find_character(self, field: str, value: Any) -> dict[str, Any]:
        """Resolve a character reference: integer id, numeric string id, or unique name/alias."""
        if value is None or isinstance(value, bool):
            raise ValueError(f"Missing required argument '{field}'.")
        if isinstance(value, int):
            row = self.characters.get(value)
            if row is None:
                raise ValueError(f"'{field}': character {value} was not found.")
            return row
        if not isinstance(value, str):
            raise ValueError(f"'{field}' must be a character id or a character name.")
        text = value.strip()
        if not text:
            raise ValueError(f"Missing required argument '{field}'.")
        matches = self._match_characters(text)
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            listed = ", ".join(f"{row['name']} (#{row['id']})" for row in matches[:6])
            raise ValueError(
                f"'{field}': '{text}' matches multiple characters: {listed}. "
                "Use the character id instead."
            )
        if text.isdigit():
            row = self.characters.get(int(text))
            if row is not None:
                return row
        raise ValueError(
            f"'{field}': character '{text}' was not found. "
            "Call list_characters or get_character_network to see names and ids."
        )

    def _character_fields(self, args: dict[str, Any], *, skip: set[str]) -> dict[str, str]:
        fields: dict[str, str] = {}
        for key, value in args.items():
            if key in skip:
                continue
            if key not in FIELD_LIMITS:
                raise ValueError(
                    f"Unknown character field '{key}'. Allowed fields: "
                    + ", ".join(CHARACTER_FIELDS)
                    + "."
                )
            if not isinstance(value, str):
                raise ValueError(f"Field '{key}' must be a string.")
            text = value.strip()
            if len(text) > FIELD_LIMITS[key]:
                raise ValueError(
                    f"Field '{key}' is too long (limit {FIELD_LIMITS[key]} characters)."
                )
            fields[key] = text
        return fields

    def tool_get_character(self, args: dict[str, Any]) -> dict[str, Any]:
        raw_id = _first_value(args, "id", "character_id")
        raw_name = _first_value(args, "name", "character_name")
        if raw_id is not None and raw_name is not None:
            raise ValueError("Provide 'id' or 'name', not both.")
        if raw_id is not None:
            character = self._find_character("id", _as_int(raw_id, "id"))
        elif raw_name is not None:
            character = self._find_character("name", raw_name)
        else:
            raise ValueError("Provide 'id' or 'name' to locate the character.")
        return {"character": _character_full(character)}

    def tool_create_character(self, args: dict[str, Any]) -> dict[str, Any]:
        fields = self._character_fields(args, skip=set())
        if not fields.get("name"):
            raise ValueError("Missing required argument 'name'.")
        record = self.characters.create(fields)
        return {"character": _character_brief(record)}

    def tool_update_character(self, args: dict[str, Any]) -> dict[str, Any]:
        raw_id = _first_value(args, "id", "character_id")
        locator = args.get("character_name")
        skip = {"id", "character_id", "character_name"}
        name_is_field = True
        if raw_id is not None:
            if locator is not None:
                raise ValueError("Provide either 'id' or 'character_name', not both.")
            character = self._find_character("id", _as_int(raw_id, "id"))
        elif locator is not None:
            character = self._find_character("character_name", locator)
        elif args.get("name") is not None:
            character = self._find_character("name", args["name"])
            name_is_field = False
        else:
            raise ValueError(
                "Provide 'id' or 'name' (or 'character_name') to locate the character."
            )
        if not name_is_field:
            skip.add("name")
        updates = self._character_fields(args, skip=skip)
        if not updates:
            raise ValueError(
                "Provide at least one field to update: " + ", ".join(CHARACTER_FIELDS) + "."
            )
        if "name" in updates and not updates["name"]:
            raise ValueError("'name' must not be empty; clear other fields with an empty string.")
        updated = self.characters.update(int(character["id"]), updates)
        if updated is None:  # pragma: no cover - located above
            raise ValueError(f"Character {character['id']} was not found.")
        return {"character": _character_brief(updated), "updated_fields": sorted(updates)}

    def tool_create_relationship(self, args: dict[str, Any]) -> dict[str, Any]:
        label = _required_str(args, "label", max_length=RELATION_LABEL_LIMIT)
        detail = (_optional_text(args, "detail", max_length=RELATION_DETAIL_LIMIT) or "").strip()
        source = self._find_character("source", args.get("source"))
        target = self._find_character("target", args.get("target"))
        relation = self.characters.create_relation(
            {
                "source_id": int(source["id"]),
                "target_id": int(target["id"]),
                "label": label,
                "detail": detail,
            }
        )
        return {"relationship": _relation_summary(relation)}

    def tool_update_relationship(self, args: dict[str, Any]) -> dict[str, Any]:
        if any(args.get(key) is not None for key in ("source", "target", "source_id", "target_id")):
            raise ValueError(
                "Changing relationship endpoints is not supported; delete the relationship and "
                "create a new one."
            )
        raw_relation_id = _first_value(args, "relationship_id", "id")
        if raw_relation_id is None:
            raise ValueError("Missing required argument 'relationship_id'.")
        relation_id = _as_int(raw_relation_id, "relationship_id")
        data: dict[str, str] = {}
        if args.get("label") is not None:
            label = args.get("label")
            if not isinstance(label, str) or not label.strip():
                raise ValueError("'label' must be a non-empty string.")
            text = label.strip()
            if len(text) > RELATION_LABEL_LIMIT:
                raise ValueError(f"'label' is too long (limit {RELATION_LABEL_LIMIT} characters).")
            data["label"] = text
        if args.get("detail") is not None:
            detail = args.get("detail")
            if not isinstance(detail, str):
                raise ValueError("'detail' must be a string.")
            text = detail.strip()
            if len(text) > RELATION_DETAIL_LIMIT:
                raise ValueError(
                    f"'detail' is too long (limit {RELATION_DETAIL_LIMIT} characters)."
                )
            data["detail"] = text
        if not data:
            raise ValueError("Provide 'label' and/or 'detail' to update.")
        relation = self.characters.update_relation(relation_id, data)
        if relation is None:
            raise ValueError(f"Relationship {relation_id} was not found.")
        return {"relationship": _relation_summary(relation)}

    def tool_delete_relationship(self, args: dict[str, Any]) -> dict[str, Any]:
        raw_id = _first_value(args, "relationship_id", "id")
        if raw_id is not None:
            relation_id = _as_int(raw_id, "relationship_id")
            existing = self.characters.get_relation(relation_id)
            if existing is None:
                raise ValueError(f"Relationship {relation_id} was not found.")
            self.characters.delete_relation(relation_id)
            return {"deleted": True, "relationship": _relation_summary(existing)}
        if args.get("source") is None or args.get("target") is None:
            raise ValueError("Provide 'relationship_id', or both 'source' and 'target'.")
        source = self._find_character("source", args.get("source"))
        target = self._find_character("target", args.get("target"))
        label = _optional_str(args, "label")
        label_key = label.strip().casefold() if label and label.strip() else None
        source_id = int(source["id"])
        target_id = int(target["id"])
        edges = self.characters.list_relations()
        matches = [
            edge
            for edge in edges
            if int(edge["source_id"]) == source_id
            and int(edge["target_id"]) == target_id
            and (label_key is None or str(edge.get("label") or "").strip().casefold() == label_key)
        ]
        if not matches:
            reverse = [
                edge
                for edge in edges
                if int(edge["source_id"]) == target_id and int(edge["target_id"]) == source_id
            ]
            if reverse:
                listed = ", ".join(f"#{edge['id']} ({edge['label']})" for edge in reverse[:6])
                raise ValueError(
                    f"No relationship from '{source['name']}' to '{target['name']}'. "
                    f"A reverse relationship exists: {listed}. Swap source/target or pass "
                    "relationship_id."
                )
            raise ValueError(
                f"No relationship from '{source['name']}' to '{target['name']}' was found. "
                "Call get_character_network to see the edges and their labels."
            )
        if len(matches) > 1:
            listed = ", ".join(f"#{edge['id']} ({edge['label']})" for edge in matches[:6])
            raise ValueError(
                f"Multiple relationships match: {listed}. Pass relationship_id instead."
            )
        edge = matches[0]
        self.characters.delete_relation(int(edge["id"]))
        return {"deleted": True, "relationship": _relation_summary(edge)}

    def tool_get_character_network(self, args: dict[str, Any]) -> dict[str, Any]:
        del args
        return self.characters.network()

    def tool_list_style_templates(self, args: dict[str, Any]) -> dict[str, Any]:
        del args
        styles = list_styles(self.config.data_dir)
        return {
            "styles": [
                {
                    "id": style.id,
                    "name": style.name,
                    "name_en": style.name_en,
                    "description": style.description,
                }
                for style in styles
            ]
        }

    async def tool_draft_image_prompts(self, args: dict[str, Any]) -> dict[str, Any]:
        source = _required_str(args, "source", max_length=500_000)
        style_id = _required_str(args, "style_id", max_length=64)
        scene_count = _optional_int(args, "scene_count") or 3
        scene_count = max(1, min(scene_count, 12))
        width = _optional_int(args, "width") or 1024
        height = _optional_int(args, "height") or 1024
        if (width, height) not in SUPPORTED_SIZES:
            raise ValueError("Supported sizes are 1024x1024, 832x1216 and 1216x832.")
        style = get_style(self.config.data_dir, style_id)
        if style is None:
            raise ValueError(f"Style '{style_id}' was not found. Call list_style_templates first.")
        article_id = _optional_int(args, "article_id")
        chapter_id = _optional_int(args, "chapter_id")
        scenes = await generate_scenes(
            self.provider,
            source,
            style,
            scene_count,
            characters=self.prompts.reference_characters(source),
        )
        run = self.prompts.persist(
            source, style, scenes, article_id, chapter_id, width, height, False
        )
        items = [
            {
                "id": item["id"],
                "scene_index": item["scene_index"],
                "source_quote": item["source_quote"],
                "positive_en": item["positive_en"],
                "negative_en": item["negative_en"],
                "final_positive": item["final_positive"],
                "positive_zh": item["positive_zh"],
                "notes": item["notes"],
            }
            for item in run["items"]
        ]
        return {
            "run_id": run["id"],
            "style_id": style.id,
            "width": width,
            "height": height,
            "items": items,
        }

    async def tool_generate_images(self, args: dict[str, Any]) -> dict[str, Any]:
        run_id = _required_int(args, "run_id")
        run = self.prompts.get_run(run_id)
        if run is None:
            raise ValueError(f"Prompt run {run_id} was not found.")
        failed: list[dict[str, Any]] = []
        selected: list[dict[str, Any]] = list(run["items"])
        requested = args.get("item_ids")
        if requested is not None:
            if not isinstance(requested, list):
                raise ValueError("'item_ids' must be an array of integers.")
            by_id = {int(item["id"]): item for item in run["items"]}
            selected = []
            for value in dict.fromkeys(_as_int(item, "item_ids") for item in requested):
                if value in by_id:
                    selected.append(by_id[value])
                else:
                    failed.append(
                        {
                            "prompt_item_id": value,
                            "error": "Prompt item is not part of this run.",
                        }
                    )
        if not selected and not failed:
            raise ValueError("This prompt run has no items to render.")
        if self.config.image.provider == "none":
            adopt_local_image_backend(self.config)
        if self.config.image.provider == "none":
            raise ValueError(
                "Image generation is disabled. No local ComfyUI (127.0.0.1:8188) or "
                "A1111 (127.0.0.1:7860) was detected. Start one or choose an image "
                "backend in Settings; the prompt items above can still be used manually."
            )
        seed = _optional_int(args, "seed")
        if seed is None:
            seed = -1
        width = int(run["width"])
        height = int(run["height"])
        images: list[dict[str, Any]] = []
        for item in selected:
            payload = {
                "prompt_item_id": item["id"],
                "run_id": run["id"],
                "positive": item["final_positive"],
                "negative": item["negative_en"],
                "seed": seed,
                "width": width,
                "height": height,
            }
            try:
                result = await self.images.generate(payload)
            except Exception as exc:
                failed.append({"prompt_item_id": item["id"], "error": str(exc)[:1000]})
                continue
            image_ids = result.get("image_ids") or []
            stored = (result.get("images") or [{}])[0]
            for image_id in image_ids:
                images.append(
                    {
                        "image_id": image_id,
                        "status": "completed",
                        "width": width,
                        "height": height,
                        "path": stored.get("path", ""),
                        "seed": stored.get("seed", seed),
                        "prompt_item_id": item["id"],
                    }
                )
        return {"images": images, "failed": failed}

    def tool_list_images(self, args: dict[str, Any]) -> dict[str, Any]:
        limit = _optional_int(args, "limit") or 10
        limit = max(1, min(limit, 50))
        rows = self.database.fetch_all(
            "SELECT id, status, backend, width, height, path, prompt_item_id, run_id, seed, "
            "created_at, error FROM images ORDER BY created_at DESC, id DESC LIMIT ?",
            (limit,),
        )
        return {"images": rows}

    def _local_image_service(self) -> LocalImageService:
        return LocalImageService(self.config)

    def tool_inspect_local_image_environment(self, args: dict[str, Any]) -> dict[str, Any]:
        service = self._local_image_service()
        report = service.recommendations()
        hardware = report.get("hardware") or {}
        models: list[dict[str, Any]] = []
        for model in report.get("models") or []:
            download_bytes = int(model.get("download_bytes") or model.get("size_bytes") or 0)
            models.append(
                {
                    "id": model.get("id"),
                    "name": model.get("name"),
                    "fit": model.get("fit"),
                    "installed": bool(model.get("installed")),
                    "recommended": bool(model.get("recommended")),
                    "download_gb": round(download_bytes / 1_000_000_000, 1),
                    "vram_gb": model.get("min_vram_gb"),
                    "ram_gb": model.get("min_ram_gb"),
                    "reason": model.get("fit_reason_en"),
                }
            )
        primary = report.get("primary")
        running = report.get("running") or {}
        installs = [item for item in (report.get("installs") or []) if isinstance(item, dict)]
        active = report.get("active_install")
        return {
            "hardware": {
                "platform": hardware.get("platform"),
                "cpu": hardware.get("cpu"),
                "cpu_threads": hardware.get("cpu_threads"),
                "ram_gb": hardware.get("ram_gb"),
                "gpu_name": hardware.get("gpu_name"),
                "vram_gb": hardware.get("vram_gb"),
                "has_gpu": bool(hardware.get("has_gpu")),
                "disk_free_gb": hardware.get("disk_free_gb"),
            },
            "recommended": (
                {
                    "id": primary.get("id"),
                    "name": primary.get("name"),
                    "fit": primary.get("fit"),
                    "installed": bool(primary.get("installed")),
                    "download_gb": round(
                        float(primary.get("download_bytes") or 0.0) / 1_000_000_000, 1
                    ),
                }
                if isinstance(primary, dict)
                else None
            ),
            "models": models,
            "installed_models": [item["id"] for item in models if item["installed"]],
            "models_root": report.get("models_root"),
            "comfyui": {
                "installs": [install.get("path") for install in installs],
                "active_install": active.get("path") if isinstance(active, dict) else None,
                "running": bool(running.get("ok")),
                "base_url": running.get("base_url") or "",
                "version": running.get("version") or "",
                "checkpoints": running.get("checkpoints") or [],
                "error": running.get("error") or "",
            },
            "image_config": report.get("configured") or {},
        }

    def tool_download_local_image_model(self, args: dict[str, Any]) -> dict[str, Any]:
        model_id = _required_str(args, "model_id", max_length=64).strip()
        action = str(args.get("action") or "start").strip().lower() or "start"
        if action not in {"start", "status", "cancel"}:
            raise ValueError("'action' must be one of: start, status, cancel.")
        service = self._local_image_service()
        if action == "start":
            status = service.start_download(model_id)
        elif action == "status":
            status = service.download_status(model_id)
        else:
            status = service.cancel_download(model_id)
        if status is None:
            message = (
                f"No download has been started for model '{model_id}'. Use action='start' to begin."
                if action != "cancel"
                else f"No active download to cancel for model '{model_id}'."
            )
            return {"model_id": model_id, "state": "not_started", "message": message}
        state = str(status.get("state") or "")
        brief: dict[str, Any] = {
            "model_id": model_id,
            "name": str(status.get("name") or model_id),
            "state": state,
            "bytes": status.get("bytes"),
            "total": status.get("total"),
            "percent": round(float(status.get("percent") or 0.0), 1),
            "speed_bps": status.get("speed_bps"),
            "eta_seconds": status.get("eta_seconds"),
            "file": status.get("file") or "",
            "mirror": status.get("mirror") or "",
            "error": status.get("error") or "",
        }
        if state in {"queued", "running"}:
            brief["message"] = (
                "Download is running in the background; call again with action='status' to "
                "follow progress and wait for state='done' before setup."
            )
        elif state == "done":
            brief["message"] = "Download complete; the model is ready to be connected."
        elif state == "cancelled":
            brief["message"] = "Download cancelled; the partial file is kept for resuming."
        try:
            model = get_catalog_model(load_model_catalog(), model_id)
        except Exception:
            model = None
        if isinstance(model, dict):
            brief["manual_url"] = model.get("url") or ""
            brief["download_page"] = model.get("download_page") or ""
        if state == "failed":
            brief["message"] = (
                "Download failed. Share the manual download page/link with the user and "
                "suggest checking the network or proxy before retrying."
            )
        return brief

    def tool_setup_local_image_backend(self, args: dict[str, Any]) -> dict[str, Any]:
        model_id = _optional_text(args, "model_id", max_length=64)
        if model_id is not None:
            model_id = model_id.strip() or None
        start = _optional_bool(args, "start_comfyui", True)
        test_generate = _optional_bool(args, "test_generate", False)
        service = self._local_image_service()
        report = service.recommendations()
        chosen_id = model_id or str((report.get("primary") or {}).get("id") or "")
        if not chosen_id:
            raise ValueError(
                "No local image model is runnable on this computer; free disk space or "
                "install a model manually first."
            )
        entry = next(
            (item for item in report.get("models") or [] if item.get("id") == chosen_id),
            None,
        )
        if entry is None:
            raise ValueError(
                f"Unknown model id '{chosen_id}'. Use inspect_local_image_environment to see "
                "the available catalog ids."
            )
        if not entry.get("installed"):
            return {
                "ok": False,
                "model_id": chosen_id,
                "state": "not_installed",
                "error": (
                    f"Model '{chosen_id}' is not installed yet. Download it first with "
                    "download_local_image_model action='start' and wait for state='done', "
                    "then call setup_local_image_backend again."
                ),
            }
        result = service.setup(model_id=chosen_id, start_comfyui=start, persist=True)
        payload: dict[str, Any] = {
            "ok": bool(result.get("ok")),
            "message": str(result.get("message") or ""),
            "model_id": chosen_id,
            "base_url": str(result.get("base_url") or ""),
            "started": bool(result.get("started")),
            "persisted": bool(result.get("persisted")),
            "config": result.get("config") or {},
        }
        if isinstance(result.get("model"), dict):
            model_entry = result["model"]
            payload["model"] = {
                "id": model_entry.get("id", chosen_id),
                "name": model_entry.get("name") or chosen_id,
                "filename": model_entry.get("filename") or "",
                "workflow": model_entry.get("workflow") or "",
            }
        if not result.get("ok"):
            payload["error"] = payload["message"]
        elif test_generate:
            outcome = service.test_generation()
            payload["test"] = {
                "ok": bool(outcome.get("ok")),
                "image_path": outcome.get("image_path") or "",
                "seed": outcome.get("seed"),
                "width": outcome.get("width"),
                "height": outcome.get("height"),
                "elapsed_seconds": outcome.get("elapsed_seconds"),
                "error": outcome.get("error") or "",
            }
        return payload

    def tool_test_local_image_generation(self, args: dict[str, Any]) -> dict[str, Any]:
        service = self._local_image_service()
        result = service.check(test=True)
        test = result.get("test") or {}
        image = self.config.image
        return {
            "ok": bool(result.get("ok")),
            "steps": [
                {
                    "id": step.get("id"),
                    "ok": bool(step.get("ok")),
                    "detail": step.get("detail") or "",
                }
                for step in (result.get("steps") or [])
                if isinstance(step, dict)
            ],
            "image_path": test.get("image_path") or "",
            "seed": test.get("seed"),
            "width": test.get("width"),
            "height": test.get("height"),
            "elapsed_seconds": test.get("elapsed_seconds"),
            "error": test.get("error") or "",
            "config": {
                "provider": image.provider,
                "base_url": image.base_url,
                "model": image.model,
                "workflow": image.workflow,
            },
        }

    async def tool_web_search(self, args: dict[str, Any]) -> dict[str, Any]:
        query = _required_str(args, "query", max_length=200)
        return {"snippets": await search_nicknames(query)}


def _loads(value: str, default: Any) -> Any:
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default
    return parsed


def _session_title(text: str) -> str:
    compact = " ".join(text.split())
    return compact[:40] or "New chat"


def _tool_message_text(result: Any) -> str:
    text = json.dumps(result, ensure_ascii=False)
    if len(text) > MAX_TOOL_MESSAGE_CHARS:
        return json.dumps({"truncated": True, "preview": text[:MAX_TOOL_MESSAGE_CHARS]})
    return text


def _article_context(article: dict[str, Any]) -> str:
    """Build the lightweight linked-article block injected into the system prompt."""
    lines = [
        "",
        "",
        f'Linked article: #{article["id"]} "{article["title"]}" '
        f"(format: {article.get('format') or 'markdown'}).",
    ]
    chapters = article.get("chapters") or []
    if chapters:
        described = "; ".join(
            f"{int(chapter.get('position') or 0) + 1}. {chapter.get('title') or 'Untitled'} "
            f"[chapter_id={chapter['id']}]"
            for chapter in chapters[:MAX_CHAPTER_TITLES]
        )
        suffix = "" if len(chapters) <= MAX_CHAPTER_TITLES else f"; … {len(chapters)} total"
        lines.append(f"Chapters: {described}{suffix}")
    body = plain_text(str(article.get("content") or "")).strip()
    if body:
        lines.append(f"Body preview: {_truncate(body, ARTICLE_CONTEXT_CHARS)}")
    elif chapters:
        first = chapters[0]
        chapter_body = plain_text(str(first.get("content") or "")).strip()
        if chapter_body:
            lines.append(
                f"Chapter 1 preview [chapter_id={first['id']}]: "
                f"{_truncate(chapter_body, ARTICLE_CONTEXT_CHARS)}"
            )
    lines.append(
        "The preview is truncated and may be stale after a write; call read_article or "
        "read_chapter when you need the exact full text, and use append_to_article to extend "
        "the body without resending it."
    )
    return "\n".join(lines)


def _supports_delta(provider: LLMProvider) -> bool:
    """Whether the provider's chat_tools accepts the optional on_delta callback."""
    try:
        parameters = inspect.signature(provider.chat_tools).parameters
    except (TypeError, ValueError):
        return False
    if "on_delta" in parameters:
        return True
    return any(parameter.kind == inspect.Parameter.VAR_KEYWORD for parameter in parameters.values())


def _reconcile_reply_text(reply_text: str, streamed_text: str) -> tuple[str, str]:
    """Return the authoritative reply text and any not-yet-streamed remainder to emit."""
    if not streamed_text:
        return reply_text, reply_text
    if not reply_text or streamed_text.startswith(reply_text):
        return streamed_text, ""
    if reply_text.startswith(streamed_text):
        return reply_text, reply_text[len(streamed_text) :]
    return streamed_text, ""


def tool_changed_domain(name: str, ok: bool = True) -> str | None:
    """Return the UI refresh domain for a successful write tool, else None."""
    if not ok:
        return None
    return TOOL_CHANGED_DOMAINS.get(name)


def _disabled_tools_note(names: Iterable[str]) -> str:
    """System-prompt addendum for clients that turned desktop-only tools off."""
    listed = ", ".join(sorted(names))
    return (
        "\n\nClient restrictions (these override older instructions and tool history): this "
        "client has some desktop-only features turned off. The following tools are disabled and "
        f"must not be called: {listed}. If the user asks for something that needs one of them, "
        "say briefly that it is unavailable on this client instead of calling the tool. "
        "Drafting image prompts with draft_image_prompts is still allowed when it is not listed: "
        "it only writes prompt text and never renders an image."
    )


class AgentService:
    """Persist agent conversations and run the tool-calling loop."""

    def __init__(
        self,
        database: Database,
        config: StoryConfig,
        *,
        provider: LLMProvider | None = None,
        disabled_tools: Iterable[str] = (),
    ):
        self.db = database
        self.config = config
        self.provider = provider
        self.disabled_tools: frozenset[str] = frozenset(str(name) for name in disabled_tools)

    # -- conversation persistence -------------------------------------------------

    def list_sessions(self) -> list[dict[str, Any]]:
        return self.db.fetch_all(
            "SELECT s.id, s.title, s.article_id, s.created_at, s.updated_at, "
            "(SELECT COUNT(*) FROM agent_messages m WHERE m.session_id = s.id) AS message_count "
            "FROM agent_sessions s ORDER BY s.updated_at DESC, s.id DESC"
        )

    def create_session(self, title: str = "", article_id: int | None = None) -> dict[str, Any]:
        if article_id is not None and ArticleService(self.db).get(int(article_id)) is None:
            raise ValueError("Article not found.")
        now = utcnow()
        session_id = self.db.execute(
            "INSERT INTO agent_sessions(title, article_id, created_at, updated_at) "
            "VALUES (?, ?, ?, ?)",
            (title.strip()[:200], article_id, now, now),
        )
        session = self.get_session(session_id)
        assert session is not None
        return session

    def get_session(self, session_id: int) -> dict[str, Any] | None:
        session = self.db.fetch_one(
            "SELECT s.id, s.title, s.article_id, s.created_at, s.updated_at, "
            "(SELECT COUNT(*) FROM agent_messages m WHERE m.session_id = s.id) AS message_count "
            "FROM agent_sessions s WHERE s.id = ?",
            (session_id,),
        )
        if session is None:
            return None
        session["messages"] = self.list_messages(session_id)
        return session

    def delete_session(self, session_id: int) -> bool:
        with self.db.transaction() as connection:
            cursor = connection.execute("DELETE FROM agent_sessions WHERE id = ?", (session_id,))
            connection.execute("DELETE FROM agent_messages WHERE session_id = ?", (session_id,))
            return cursor.rowcount > 0

    def rename_session(self, session_id: int, title: str) -> dict[str, Any] | None:
        text = title.strip()[:200]
        if not text:
            raise ValueError("Title must not be empty.")
        self.db.execute(
            "UPDATE agent_sessions SET title = ?, updated_at = ? WHERE id = ?",
            (text, utcnow(), session_id),
        )
        return self.get_session(session_id)

    def list_messages(self, session_id: int) -> list[dict[str, Any]]:
        rows = self.db.fetch_all(
            "SELECT * FROM agent_messages WHERE session_id = ? ORDER BY id", (session_id,)
        )
        messages: list[dict[str, Any]] = []
        for row in rows:
            tool_record = row["role"] == "tool"
            raw_result = row["tool_result"]
            result: Any
            if tool_record:
                result = _loads(raw_result, raw_result)
            else:
                result = _loads(raw_result, "") if raw_result else ""
            messages.append(
                {
                    "id": row["id"],
                    "session_id": row["session_id"],
                    "role": row["role"],
                    "content": row["content"],
                    "tool_calls": _loads(row["tool_calls"], []),
                    "tool_call_id": row["tool_call_id"],
                    "tool_name": row["tool_name"],
                    "tool_args": _loads(row["tool_args"], {}),
                    "tool_result": result,
                    "tool_ok": bool(row["tool_ok"]),
                    "created_at": row["created_at"],
                }
            )
        return messages

    # -- agent loop ----------------------------------------------------------------

    def _touch(self, session_id: int) -> None:
        self.db.execute(
            "UPDATE agent_sessions SET updated_at = ? WHERE id = ?", (utcnow(), session_id)
        )

    def _system_prompt(self, session: dict[str, Any]) -> str:
        prompt = SYSTEM_PROMPT
        article_id = session.get("article_id")
        if article_id is not None:
            article = ArticleService(self.db).get(int(article_id))
            if article:
                prompt += _article_context(article)
        prompt += (
            "\n\nCurrent image backend status (live, overrides older tool errors in the "
            f"history): {self._image_backend_status()}."
        )
        if self.disabled_tools:
            prompt += _disabled_tools_note(self.disabled_tools)
        return prompt

    def _tool_schemas(self) -> list[dict[str, Any]]:
        """Tool schemas sent to the model; tools disabled on this client are hidden."""
        if not self.disabled_tools:
            return TOOL_SCHEMAS
        return [
            schema
            for schema in TOOL_SCHEMAS
            if str((schema.get("function") or {}).get("name") or "") not in self.disabled_tools
        ]

    def _image_backend_status(self) -> str:
        """Describe the image backend right now, probing local services when unset."""
        if self.config.image.provider == "none":
            adopt_local_image_backend(self.config)
        provider = self.config.image.provider
        if provider == "none":
            return (
                "disabled - no local ComfyUI (127.0.0.1:8188) or A1111 (127.0.0.1:7860) "
                "detected and no backend is chosen in Settings"
            )
        base_url = self.config.image.base_url
        if base_url:
            return f"available - {provider} at {base_url}"
        return f"available - {provider}"

    def _start_tool_turn(
        self,
        provider: LLMProvider,
        messages: list[dict[str, Any]],
    ) -> tuple[asyncio.Queue[tuple[str, Any]], asyncio.Task[None]]:
        """Run provider.chat_tools in a task, forwarding streamed text chunks through a queue."""
        queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()

        async def on_delta(chunk: str) -> None:
            if chunk:
                queue.put_nowait(("delta", chunk))

        async def runner() -> None:
            try:
                result = await provider.chat_tools(
                    messages, self._tool_schemas(), on_delta=on_delta
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                queue.put_nowait(("error", exc))
            else:
                queue.put_nowait(("result", result))

        return queue, asyncio.create_task(runner())

    def _llm_messages(self, session: dict[str, Any]) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self._system_prompt(session)}
        ]
        rows = list(session.get("messages") or [])[-MAX_HISTORY_MESSAGES:]
        while rows and rows[0]["role"] != "user":
            rows.pop(0)
        for row in rows:
            role = row["role"]
            if role == "user":
                messages.append({"role": "user", "content": row["content"]})
            elif role == "assistant":
                entry: dict[str, Any] = {
                    "role": "assistant",
                    "content": row.get("content") or "",
                }
                calls = row.get("tool_calls") or []
                if calls:
                    entry["tool_calls"] = [
                        {
                            "id": call.get("id", ""),
                            "type": "function",
                            "function": {
                                "name": call.get("name", ""),
                                "arguments": json.dumps(
                                    call.get("arguments") or {}, ensure_ascii=False
                                ),
                            },
                        }
                        for call in calls
                    ]
                messages.append(entry)
            elif role == "tool":
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": row.get("tool_call_id", ""),
                        "name": row.get("tool_name", ""),
                        "content": _tool_message_text(row.get("tool_result")),
                    }
                )
        return messages

    def _save_assistant(self, session_id: int, content: str, calls: list[dict[str, Any]]) -> None:
        self.db.execute(
            "INSERT INTO agent_messages(session_id, role, content, tool_calls, created_at) "
            "VALUES (?, 'assistant', ?, ?, ?)",
            (
                session_id,
                content,
                json.dumps(calls, ensure_ascii=False),
                utcnow(),
            ),
        )

    def _save_tool(
        self,
        session_id: int,
        call_id: str,
        name: str,
        arguments: dict[str, Any],
        result: Any,
        ok: bool,
    ) -> None:
        self.db.execute(
            "INSERT INTO agent_messages(session_id, role, content, tool_call_id, tool_name, "
            "tool_args, tool_result, tool_ok, created_at) "
            "VALUES (?, 'tool', '', ?, ?, ?, ?, ?, ?)",
            (
                session_id,
                call_id,
                name,
                json.dumps(arguments, ensure_ascii=False),
                json.dumps(result, ensure_ascii=False),
                int(ok),
                utcnow(),
            ),
        )

    async def stream_reply(
        self,
        session_id: int,
        content: str,
        *,
        article_id: int | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        session = self.get_session(session_id)
        if session is None:
            raise ValueError("Session not found.")
        text = content.strip()
        if not text:
            raise ValueError("Message must not be empty.")
        provider = self.provider or create_llm(self.config.llm)
        now = utcnow()
        self.db.execute(
            "INSERT INTO agent_messages(session_id, role, content, created_at) "
            "VALUES (?, 'user', ?, ?)",
            (session_id, text, now),
        )
        updates = ["updated_at = ?"]
        parameters: list[Any] = [now]
        if not session["title"].strip():
            updates.append("title = ?")
            parameters.append(_session_title(text))
        if article_id is not None:
            updates.append("article_id = ?")
            parameters.append(article_id)
        parameters.append(session_id)
        self.db.execute(
            f"UPDATE agent_sessions SET {', '.join(updates)} WHERE id = ?", tuple(parameters)
        )
        session = self.get_session(session_id) or session
        messages = self._llm_messages(session)
        toolbox = AgentToolbox(self.db, self.config, provider)

        for _step in range(MAX_AGENT_STEPS):
            if should_cancel is not None and should_cancel():
                yield {"type": "cancelled"}
                return
            streamed_parts: list[str] = []
            reply: ChatResult | None = None
            if _supports_delta(provider):
                queue, task = self._start_tool_turn(provider, messages)
                try:
                    while True:
                        try:
                            kind, payload = await asyncio.wait_for(queue.get(), timeout=0.25)
                        except TimeoutError:
                            if should_cancel is not None and should_cancel():
                                yield {"type": "cancelled"}
                                return
                            continue
                        if kind == "delta":
                            if should_cancel is not None and should_cancel():
                                yield {"type": "cancelled"}
                                return
                            streamed_parts.append(str(payload))
                            yield {"type": "delta", "text": str(payload)}
                            continue
                        if kind == "error":
                            raise payload
                        reply = payload
                        break
                finally:
                    if not task.done():
                        task.cancel()
                        with contextlib.suppress(asyncio.CancelledError, Exception):
                            await task
            else:
                reply = await provider.chat_tools(messages, self._tool_schemas())
            if reply is None:  # pragma: no cover - defensive
                raise RuntimeError("The provider returned no reply.")
            reply_text, tail = _reconcile_reply_text(reply.content or "", "".join(streamed_parts))
            if tail:
                yield {"type": "delta", "text": tail}
            calls = reply.tool_calls or []
            if not reply_text and not calls:
                self._touch(session_id)
                yield {"type": "done"}
                return
            call_payload = [
                {"id": call.id, "name": call.name, "arguments": call.arguments} for call in calls
            ]
            self._save_assistant(session_id, reply_text, call_payload)
            if not calls:
                self._touch(session_id)
                yield {"type": "done"}
                return
            messages.append(
                {
                    "role": "assistant",
                    "content": reply_text,
                    "tool_calls": [
                        {
                            "id": call.id,
                            "type": "function",
                            "function": {
                                "name": call.name,
                                "arguments": json.dumps(call.arguments, ensure_ascii=False),
                            },
                        }
                        for call in calls
                    ],
                }
            )
            for call in calls:
                if should_cancel is not None and should_cancel():
                    yield {"type": "cancelled"}
                    return
                yield {
                    "type": "tool_call",
                    "id": call.id,
                    "name": call.name,
                    "arguments": call.arguments,
                }
                try:
                    if call.name in self.disabled_tools:
                        # The model ignored the filtered schema list: refuse without executing.
                        result = dict(DISABLED_TOOL_RESULT)
                        ok = False
                    else:
                        result = await toolbox.execute(call.name, call.arguments)
                        ok = True
                except Exception as exc:
                    result = {"error": str(exc)[:2000]}
                    ok = False
                self._save_tool(session_id, call.id, call.name, call.arguments, result, ok)
                event: dict[str, Any] = {
                    "type": "tool_result",
                    "id": call.id,
                    "name": call.name,
                    "ok": ok,
                    "result": result,
                }
                changed = tool_changed_domain(call.name, ok)
                if changed is not None:
                    event["changed"] = changed
                yield event
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "name": call.name,
                        "content": _tool_message_text(result),
                    }
                )
        self._touch(session_id)
        yield {
            "type": "error",
            "kind": "agent",
            "message": "The agent reached the maximum number of steps without finishing.",
        }
        yield {"type": "done"}
