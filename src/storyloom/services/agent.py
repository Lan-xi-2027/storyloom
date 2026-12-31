"""Creative agent: persistent conversations with tool-calling over local services."""

from __future__ import annotations

import inspect
import json
from collections.abc import AsyncIterator, Callable
from typing import Any

from storyloom.config import StoryConfig
from storyloom.db import Database, utcnow
from storyloom.promptlab.styles import get_style, list_styles
from storyloom.providers.base import LLMProvider
from storyloom.providers.llm.registry import create_llm
from storyloom.services.articles import ArticleService
from storyloom.services.characters import CharacterService
from storyloom.services.images import ImageService
from storyloom.services.promptlab import PromptService, generate_scenes
from storyloom.services.web_search import search_nicknames

MAX_AGENT_STEPS = 8
MAX_HISTORY_MESSAGES = 60
MAX_TOOL_MESSAGE_CHARS = 16_000
MAX_ARTICLE_CHARS = 24_000
MAX_CHAPTER_CHARS = 12_000
SUPPORTED_SIZES = {(1024, 1024), (832, 1216), (1216, 832)}

SYSTEM_PROMPT = """You are StoryLoom's creative agent, embedded in a local-first writing \
studio. You help the user write, revise, organize, and illustrate articles.

How to work:
- Use the tools to read the real articles, chapters, character profiles, relationships, and \
style templates before referencing them. Never invent content you have not read.
- When writing or revising, preserve the user's language, tone, and formatting conventions, and \
keep character names, aliases, and relationships consistent with the stored profiles.
- When asked for illustrations, choose a fitting style template, call draft_image_prompts on the \
relevant passage, review the prompt items, then call generate_images to render them. Report the \
image IDs and where to find them. If no image backend is configured, explain that and still \
deliver the prompts.
- Write tools change the user's library. Use them only when the user's request implies it, and \
summarize exactly what changed (article or chapter IDs and titles).
- Keep tool arguments small and targeted. Quote only the passages you need.
- Use web_search only when online facts, names, or references are needed.
- Reply in the user's language. Keep the final reply concise and useful; use Markdown when it helps.
- If a tool fails, explain the error briefly and continue when possible."""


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

TOOL_SCHEMAS: list[dict[str, Any]] = [
    _schema(
        "list_articles",
        "List the most recently updated articles in the library, optionally filtered by a query.",
        {"query": {**_STR, "description": "Optional title/content substring filter."}},
    ),
    _schema(
        "search_articles",
        "Search articles by title or content and return a short list of matches.",
        {
            "query": {**_STR, "description": "Text to search for."},
            "limit": {**_INT, "description": "Maximum results (1-20, default 8)."},
        },
        ["query"],
    ),
    _schema(
        "read_article",
        "Read one article with its chapters. Always read before rewriting or continuing it.",
        {"article_id": {**_INT, "description": "Article ID from list_articles."}},
        ["article_id"],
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
        "List stored character profiles, optionally filtered by a query.",
        {"query": {**_STR, "description": "Optional name/alias/role/summary filter."}},
    ),
    _schema(
        "get_character_network",
        "Return the character relationship network: nodes (characters) and labeled edges.",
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


def _clip_article(article: dict[str, Any]) -> dict[str, Any]:
    content = str(article.get("content") or "")
    chapters = []
    for chapter in (article.get("chapters") or [])[:50]:
        chapter_content = str(chapter.get("content") or "")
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

    def tool_list_articles(self, args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("query") or "").strip()[:200]
        return {"articles": self.articles.list(query)}

    def tool_search_articles(self, args: dict[str, Any]) -> dict[str, Any]:
        query = _required_str(args, "query", max_length=200)
        limit = _optional_int(args, "limit") or 8
        limit = max(1, min(limit, 20))
        return {"articles": self.articles.list(query)[:limit]}

    def tool_read_article(self, args: dict[str, Any]) -> dict[str, Any]:
        article_id = _required_int(args, "article_id")
        article = self.articles.get(article_id)
        if article is None:
            raise ValueError(f"Article {article_id} was not found.")
        return {"article": _clip_article(article)}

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
        updated = self.articles.update(article_id, title, content)
        if updated is None:
            raise ValueError(f"Article {article_id} was not found.")
        return {"article": _article_brief(updated)}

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
        chapter = self.articles.update_chapter(chapter_id, title, content)
        if chapter is None:
            raise ValueError(f"Chapter {chapter_id} was not found.")
        return {"chapter": _chapter_brief(chapter)}

    def tool_list_characters(self, args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("query") or "").strip()[:200]
        fields = ("id", "name", "aliases", "role", "summary", "personality", "appearance")
        characters = self.characters.list(query)[:50]
        return {
            "characters": [
                {key: character.get(key, "") for key in fields} for character in characters
            ]
        }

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
        scenes = await generate_scenes(self.provider, source, style, scene_count)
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
            raise ValueError(
                "Image generation is disabled. Choose an image backend in Settings first; "
                "the prompt items above can still be used manually."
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


class AgentService:
    """Persist agent conversations and run the tool-calling loop."""

    def __init__(
        self,
        database: Database,
        config: StoryConfig,
        *,
        provider: LLMProvider | None = None,
    ):
        self.db = database
        self.config = config
        self.provider = provider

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
                prompt += (
                    f"\n\nCurrent article context: article #{article['id']} — "
                    f'"{article["title"]}". Call read_article to load its full content before '
                    "editing or illustrating it."
                )
        return prompt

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
            reply = await provider.chat_tools(messages, TOOL_SCHEMAS)
            reply_text = reply.content or ""
            calls = reply.tool_calls or []
            if not reply_text and not calls:
                self._touch(session_id)
                yield {"type": "done"}
                return
            call_payload = [
                {"id": call.id, "name": call.name, "arguments": call.arguments} for call in calls
            ]
            self._save_assistant(session_id, reply_text, call_payload)
            if reply_text:
                yield {"type": "delta", "text": reply_text}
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
                    result = await toolbox.execute(call.name, call.arguments)
                    ok = True
                except Exception as exc:
                    result = {"error": str(exc)[:2000]}
                    ok = False
                self._save_tool(session_id, call.id, call.name, call.arguments, result, ok)
                yield {
                    "type": "tool_result",
                    "id": call.id,
                    "name": call.name,
                    "ok": ok,
                    "result": result,
                }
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
