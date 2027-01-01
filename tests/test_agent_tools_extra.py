"""Extra agent coverage: character/relationship tools, appends, streaming, and context."""

from __future__ import annotations

import asyncio
import json

import pytest

from storyloom.db import Database
from storyloom.demo import seed_demo
from storyloom.providers.base import ChatResult, ToolCall
from storyloom.providers.llm.demo import DemoLLMProvider
from storyloom.services.agent import (
    MAX_AGENT_STEPS,
    MAX_CHAPTER_CHARS,
    SYSTEM_PROMPT,
    TOOL_CHANGED_DOMAINS,
    TOOL_SCHEMAS,
    AgentService,
    AgentToolbox,
)
from storyloom.services.articles import ArticleService
from storyloom.services.characters import CharacterService
from tests.test_bootstrap import demo_config


def database(tmp_path):
    config = demo_config(tmp_path)
    db = Database(config.data_dir)
    db.initialize()
    seed_demo(db)
    return config, db


def run_tool(toolbox, name, arguments):
    return asyncio.run(toolbox.execute(name, arguments))


async def run_events(service, session_id, content, **kwargs):
    return [event async for event in service.stream_reply(session_id, content, **kwargs)]


class ScriptedProvider(DemoLLMProvider):
    """Scripted replies without on_delta support (legacy provider shape)."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.seen = []

    def _next(self, messages):
        if not self.replies:
            return ChatResult(content="finished")
        reply = self.replies.pop(0)
        return reply(messages) if callable(reply) else reply

    async def chat_tools(self, messages, tools):
        self.seen.append(list(messages))
        return self._next(messages)


class StreamingProvider(ScriptedProvider):
    """Scripted replies that stream ChatResult.content through on_delta in two chunks."""

    async def chat_tools(self, messages, tools, *, on_delta=None):
        self.seen.append(list(messages))
        reply = self._next(messages)
        if on_delta is not None and reply.content:
            middle = len(reply.content) // 2
            for chunk in (reply.content[:middle], reply.content[middle:]):
                if chunk:
                    await on_delta(chunk)
        return reply


def test_tool_schemas_match_every_toolbox_method():
    methods = {name[len("tool_") :] for name in dir(AgentToolbox) if name.startswith("tool_")}
    schema_names = {schema["function"]["name"] for schema in TOOL_SCHEMAS}
    assert schema_names == methods
    for schema in TOOL_SCHEMAS:
        function = schema["function"]
        assert function["description"].strip()
        properties = function["parameters"]["properties"]
        for field in function["parameters"]["required"]:
            assert field in properties, (function["name"], field)
    assert {
        "get_character",
        "create_character",
        "update_character",
        "create_relationship",
        "update_relationship",
        "delete_relationship",
        "append_to_article",
        "read_chapter",
    } <= schema_names
    assert set(TOOL_CHANGED_DOMAINS) <= schema_names
    assert set(TOOL_CHANGED_DOMAINS.values()) == {
        "articles",
        "characters",
        "relations",
        "prompts",
        "images",
        "localgen",
    }
    assert MAX_AGENT_STEPS == 12


def test_character_tools_crud_and_validation(tmp_path):
    config, db = database(tmp_path)
    toolbox = AgentToolbox(db, config, DemoLLMProvider())

    created = run_tool(
        toolbox,
        "create_character",
        {"name": "蓝晞", "role": "主角", "age": "22岁", "aliases": "晞晞"},
    )["character"]
    character_id = created["id"]
    stored = run_tool(toolbox, "get_character", {"id": character_id})["character"]
    assert stored["id"] == character_id
    assert stored["name"] == "蓝晞"
    assert stored["role"] == "主角"
    assert stored["age"] == "22岁"
    assert stored["aliases"] == "晞晞"
    assert stored["personality"] == ""
    for field in (
        "appearance",
        "background",
        "relationships",
        "voice",
        "catchphrases",
        "notes",
        "source",
        "updated_at",
    ):
        assert field in stored

    by_name = run_tool(toolbox, "get_character", {"name": "蓝晞"})["character"]
    assert by_name["id"] == character_id
    by_alias = run_tool(toolbox, "get_character", {"name": "晞晞"})["character"]
    assert by_alias["id"] == character_id
    by_character_id = run_tool(toolbox, "get_character", {"character_id": character_id})
    assert by_character_id["character"]["name"] == "蓝晞"

    updated = run_tool(
        toolbox,
        "update_character",
        {"id": character_id, "role": "自由摄影师", "notes": "持有蝴蝶刀"},
    )
    assert updated["updated_fields"] == ["notes", "role"]
    record = run_tool(toolbox, "get_character", {"id": character_id})["character"]
    assert record["role"] == "自由摄影师"
    assert record["notes"] == "持有蝴蝶刀"
    assert record["age"] == "22岁"

    cleared = run_tool(toolbox, "update_character", {"name": "蓝晞", "age": ""})
    assert cleared["updated_fields"] == ["age"]
    assert run_tool(toolbox, "get_character", {"id": character_id})["character"]["age"] == ""

    renamed = run_tool(toolbox, "update_character", {"id": character_id, "name": "蓝晞·改"})
    assert renamed["character"]["name"] == "蓝晞·改"
    assert (
        run_tool(toolbox, "get_character", {"id": character_id})["character"]["name"] == "蓝晞·改"
    )
    # Locating by name never renames: `name` is only the locator in that case.
    via_name = run_tool(
        toolbox, "update_character", {"character_name": "蓝晞·改", "role": "摄影师"}
    )
    assert via_name["character"]["name"] == "蓝晞·改"
    assert via_name["character"]["role"] == "摄影师"

    listing = run_tool(toolbox, "list_characters", {"query": "蓝"})["characters"]
    assert listing and set(listing[0]) == {"id", "name", "aliases", "role", "summary"}

    with pytest.raises(ValueError, match="Missing required argument 'name'"):
        run_tool(toolbox, "create_character", {"role": "x"})
    with pytest.raises(ValueError, match="Unknown character field"):
        run_tool(toolbox, "create_character", {"name": "甲", "hobby": "x"})
    with pytest.raises(ValueError, match="must be a string"):
        run_tool(toolbox, "create_character", {"name": "甲", "age": 22})
    with pytest.raises(ValueError, match="too long"):
        run_tool(toolbox, "create_character", {"name": "甲", "role": "x" * 201})
    with pytest.raises(ValueError, match="was not found"):
        run_tool(toolbox, "get_character", {"id": 9999})
    with pytest.raises(ValueError, match="Provide 'id' or 'name'"):
        run_tool(toolbox, "get_character", {})
    with pytest.raises(ValueError, match="not both"):
        run_tool(toolbox, "get_character", {"id": character_id, "name": "蓝晞·改"})
    with pytest.raises(ValueError, match="at least one field"):
        run_tool(toolbox, "update_character", {"id": character_id})
    with pytest.raises(ValueError, match="must not be empty"):
        run_tool(toolbox, "update_character", {"id": character_id, "name": ""})
    with pytest.raises(ValueError, match="Unknown character field"):
        run_tool(toolbox, "update_character", {"id": character_id, "hobby": "x"})
    with pytest.raises(ValueError, match="not both"):
        run_tool(
            toolbox,
            "update_character",
            {"id": character_id, "character_name": "蓝晞·改", "role": "x"},
        )


def test_character_name_resolution_is_unique_and_alias_aware(tmp_path):
    config, db = database(tmp_path)
    toolbox = AgentToolbox(db, config, DemoLLMProvider())
    characters = CharacterService(db)
    characters.create({"name": "蓝晞", "aliases": "小晞"})
    second = characters.create({"name": "蓝晓", "aliases": "小晞, 妹妹"})

    assert run_tool(toolbox, "get_character", {"name": "妹妹"})["character"]["id"] == second["id"]
    with pytest.raises(ValueError, match="multiple characters"):
        run_tool(toolbox, "get_character", {"name": "小晞"})
    with pytest.raises(ValueError, match="was not found"):
        run_tool(toolbox, "get_character", {"name": "不存在"})
    with pytest.raises(ValueError, match="multiple characters"):
        run_tool(toolbox, "update_character", {"name": "小晞", "role": "x"})


def test_relationship_tools_resolve_names_and_validate(tmp_path):
    config, db = database(tmp_path)
    toolbox = AgentToolbox(db, config, DemoLLMProvider())
    characters = CharacterService(db)
    xi = characters.create({"name": "蓝晞", "aliases": "晞晞"})
    xiao = characters.create({"name": "蓝晓"})
    ya = characters.create({"name": "巴雅"})

    relation = run_tool(
        toolbox,
        "create_relationship",
        {"source": "蓝晓", "target": "蓝晞", "label": "双胞胎妹妹", "detail": "同一天出生"},
    )["relationship"]
    assert relation["source_id"] == xiao["id"]
    assert relation["target_id"] == xi["id"]
    assert relation["source_name"] == "蓝晓"
    assert relation["target_name"] == "蓝晞"
    assert relation["label"] == "双胞胎妹妹"
    assert relation["detail"] == "同一天出生"

    second = run_tool(
        toolbox,
        "create_relationship",
        {"source": ya["id"], "target": "晞晞", "label": "朋友"},
    )["relationship"]
    third = run_tool(
        toolbox,
        "create_relationship",
        {"source": str(xi["id"]), "target": str(xiao["id"]), "label": "姐姐"},
    )["relationship"]
    assert third["source_id"] == xi["id"]
    assert third["target_id"] == xiao["id"]

    updated = run_tool(
        toolbox,
        "update_relationship",
        {"relationship_id": relation["id"], "label": "妹妹", "detail": ""},
    )["relationship"]
    assert updated["label"] == "妹妹"
    assert updated["detail"] == ""
    assert len(run_tool(toolbox, "get_character_network", {})["edges"]) == 3

    with pytest.raises(ValueError, match="itself"):
        run_tool(
            toolbox,
            "create_relationship",
            {"source": "蓝晓", "target": "蓝晓", "label": "自己"},
        )
    with pytest.raises(ValueError, match="already exists"):
        run_tool(
            toolbox,
            "create_relationship",
            {"source": "蓝晞", "target": "蓝晓", "label": "姐姐"},
        )
    with pytest.raises(ValueError, match="Missing required argument 'label'"):
        run_tool(toolbox, "create_relationship", {"source": "蓝晓", "target": "蓝晞"})
    with pytest.raises(ValueError, match="was not found"):
        run_tool(
            toolbox,
            "create_relationship",
            {"source": "无名", "target": "蓝晞", "label": "x"},
        )
    with pytest.raises(ValueError, match="was not found"):
        run_tool(
            toolbox,
            "create_relationship",
            {"source": 9999, "target": "蓝晞", "label": "x"},
        )
    with pytest.raises(ValueError, match="Changing relationship endpoints"):
        run_tool(
            toolbox,
            "update_relationship",
            {"relationship_id": relation["id"], "source": "蓝晓"},
        )
    with pytest.raises(ValueError, match="Provide 'label' and/or 'detail'"):
        run_tool(toolbox, "update_relationship", {"relationship_id": relation["id"]})
    with pytest.raises(ValueError, match="was not found"):
        run_tool(toolbox, "update_relationship", {"relationship_id": 9999, "label": "x"})
    with pytest.raises(ValueError, match="too long"):
        run_tool(
            toolbox,
            "update_relationship",
            {"relationship_id": relation["id"], "label": "长" * 61},
        )
    with pytest.raises(ValueError, match="must be a non-empty string"):
        run_tool(
            toolbox,
            "update_relationship",
            {"relationship_id": relation["id"], "label": "  "},
        )
    with pytest.raises(ValueError, match="Missing required argument 'relationship_id'"):
        run_tool(toolbox, "update_relationship", {"label": "x"})

    # Reverse-direction delete lookup explains the direction instead of guessing.
    with pytest.raises(ValueError, match="reverse relationship"):
        run_tool(toolbox, "delete_relationship", {"source": "蓝晞", "target": "巴雅"})

    run_tool(
        toolbox,
        "create_relationship",
        {"source": "蓝晓", "target": "蓝晞", "label": "对手"},
    )
    with pytest.raises(ValueError, match="Multiple relationships match"):
        run_tool(toolbox, "delete_relationship", {"source": "蓝晓", "target": "蓝晞"})
    specific = run_tool(
        toolbox,
        "delete_relationship",
        {"source": "蓝晓", "target": "蓝晞", "label": "对手"},
    )
    assert specific["deleted"] is True
    assert specific["relationship"]["label"] == "对手"

    by_id = run_tool(toolbox, "delete_relationship", {"relationship_id": second["id"]})
    assert by_id["relationship"]["label"] == "朋友"
    with pytest.raises(ValueError, match="was not found"):
        run_tool(toolbox, "delete_relationship", {"relationship_id": second["id"]})
    with pytest.raises(ValueError, match="Provide 'relationship_id', or both"):
        run_tool(toolbox, "delete_relationship", {})

    # A shared alias makes name resolution ambiguous.
    characters.create({"name": "蓝汐", "aliases": "蓝晓"})
    with pytest.raises(ValueError, match="multiple characters"):
        run_tool(
            toolbox,
            "create_relationship",
            {"source": "蓝晓", "target": "蓝晞", "label": "x"},
        )


def test_append_to_article_read_chapter_and_compact_listing(tmp_path):
    config, db = database(tmp_path)
    toolbox = AgentToolbox(db, config, DemoLLMProvider())
    article = run_tool(toolbox, "read_article", {"article_id": 1})["article"]

    listing = run_tool(toolbox, "list_articles", {})["articles"]
    assert set(listing[0]) == {
        "id",
        "title",
        "format",
        "updated_at",
        "chapter_count",
        "excerpt",
    }
    assert listing[0]["chapter_count"] == len(article["chapters"])
    assert "content" not in listing[0]
    searched = run_tool(toolbox, "search_articles", {"query": "Bellweather", "limit": 5})
    assert searched["articles"]
    assert "content" not in searched["articles"][0]

    created = run_tool(toolbox, "create_article", {"title": "追加测试", "content": "第一段。"})[
        "article"
    ]
    first = run_tool(
        toolbox, "append_to_article", {"article_id": created["id"], "text": "第二段。"}
    )
    assert first["appended_chars"] == 4
    content = db.fetch_one("SELECT content FROM articles WHERE id = ?", (created["id"],))["content"]
    assert content == "第一段。\n\n第二段。"
    run_tool(toolbox, "append_to_article", {"article_id": created["id"], "text": "第三段。"})
    content = db.fetch_one("SELECT content FROM articles WHERE id = ?", (created["id"],))["content"]
    assert content == "第一段。\n\n第二段。\n\n第三段。"

    run_tool(toolbox, "update_article", {"article_id": created["id"], "content": "开头\n"})
    run_tool(toolbox, "append_to_article", {"article_id": created["id"], "text": "接着"})
    content = db.fetch_one("SELECT content FROM articles WHERE id = ?", (created["id"],))["content"]
    assert content == "开头\n\n接着"

    empty = run_tool(toolbox, "create_article", {"title": "空文章"})["article"]
    run_tool(toolbox, "append_to_article", {"article_id": empty["id"], "text": "只有一段"})
    content = db.fetch_one("SELECT content FROM articles WHERE id = ?", (empty["id"],))["content"]
    assert content == "只有一段"

    chapter_id = article["chapters"][0]["id"]
    chapter = run_tool(toolbox, "read_chapter", {"chapter_id": chapter_id})["chapter"]
    assert chapter["article_id"] == 1
    assert chapter["title"] == article["chapters"][0]["title"]
    assert chapter["content"].startswith(article["chapters"][0]["content"][:20])
    assert chapter["truncated"] is False

    long_chapter = run_tool(
        toolbox,
        "add_chapter",
        {
            "article_id": created["id"],
            "title": "长章",
            "content": "字" * (MAX_CHAPTER_CHARS + 10),
        },
    )["chapter"]
    read_long = run_tool(toolbox, "read_chapter", {"chapter_id": long_chapter["id"]})["chapter"]
    assert read_long["truncated"] is True
    assert "[truncated]" in read_long["content"]

    with pytest.raises(ValueError, match="was not found"):
        run_tool(toolbox, "append_to_article", {"article_id": 9999, "text": "x"})
    with pytest.raises(ValueError, match="Missing required argument 'text'"):
        run_tool(toolbox, "append_to_article", {"article_id": created["id"]})
    with pytest.raises(ValueError, match="was not found"):
        run_tool(toolbox, "read_chapter", {"chapter_id": 9999})
    with pytest.raises(ValueError, match="Missing required argument 'chapter_id'"):
        run_tool(toolbox, "read_chapter", {})


def test_stream_reply_marks_changed_domains_for_write_tools(tmp_path):
    config, db = database(tmp_path)
    provider = ScriptedProvider(
        [
            ChatResult(tool_calls=[ToolCall(id="c1", name="list_characters", arguments={})]),
            ChatResult(
                tool_calls=[
                    ToolCall(
                        id="c2",
                        name="create_character",
                        arguments={"name": "蓝晞", "role": "主角"},
                    )
                ]
            ),
            ChatResult(
                tool_calls=[
                    ToolCall(
                        id="c3",
                        name="create_character",
                        arguments={"name": "蓝晓", "role": "妹妹"},
                    )
                ]
            ),
            ChatResult(
                tool_calls=[
                    ToolCall(
                        id="c4",
                        name="create_relationship",
                        arguments={"source": "蓝晓", "target": "蓝晞", "label": "双胞胎妹妹"},
                    )
                ]
            ),
            lambda messages: ChatResult(
                tool_calls=[
                    ToolCall(
                        id="c5",
                        name="update_relationship",
                        arguments={
                            "relationship_id": json.loads(messages[-1]["content"])["relationship"][
                                "id"
                            ],
                            "label": "妹妹",
                        },
                    )
                ]
            ),
            lambda messages: ChatResult(
                tool_calls=[
                    ToolCall(
                        id="c6",
                        name="delete_relationship",
                        arguments={
                            "relationship_id": json.loads(messages[-1]["content"])["relationship"][
                                "id"
                            ]
                        },
                    )
                ]
            ),
            ChatResult(
                tool_calls=[
                    ToolCall(
                        id="c7",
                        name="update_character",
                        arguments={"name": "蓝晞", "age": "22岁"},
                    )
                ]
            ),
            ChatResult(
                tool_calls=[
                    ToolCall(
                        id="c8",
                        name="append_to_article",
                        arguments={"article_id": 1, "text": "补充一段。"},
                    )
                ]
            ),
            ChatResult(
                tool_calls=[
                    ToolCall(
                        id="c9",
                        name="create_relationship",
                        arguments={"source": "蓝晞", "target": "蓝晞", "label": "自己"},
                    )
                ]
            ),
            ChatResult(content="整理完成。"),
        ]
    )
    service = AgentService(db, config, provider=provider)
    session = service.create_session(article_id=1)
    events = asyncio.run(run_events(service, session["id"], "整理角色和关系"))
    results = {event["id"]: event for event in events if event["type"] == "tool_result"}
    assert results["c1"]["ok"] is True
    assert "changed" not in results["c1"]
    assert results["c2"]["changed"] == "characters"
    assert results["c3"]["changed"] == "characters"
    assert results["c4"]["changed"] == "relations"
    assert results["c5"]["changed"] == "relations"
    assert results["c6"]["changed"] == "relations"
    assert results["c7"]["changed"] == "characters"
    assert results["c8"]["changed"] == "articles"
    assert results["c9"]["ok"] is False
    assert "changed" not in results["c9"]
    assert events[-2] == {"type": "delta", "text": "整理完成。"}
    assert events[-1] == {"type": "done"}

    assert db.fetch_all("SELECT * FROM character_relations") == []
    xi = db.fetch_one("SELECT * FROM characters WHERE name = '蓝晞'")
    assert xi["age"] == "22岁"
    article = db.fetch_one("SELECT content FROM articles WHERE id = 1")
    assert article["content"].endswith("补充一段。")


def test_streaming_provider_deltas_are_emitted_once_and_saved(tmp_path):
    config, db = database(tmp_path)
    provider = StreamingProvider(
        [
            ChatResult(
                content="我来读一下。",
                tool_calls=[ToolCall(id="c1", name="list_articles", arguments={})],
            ),
            ChatResult(content="全部读完了。"),
        ]
    )
    service = AgentService(db, config, provider=provider)
    session = service.create_session()
    events = asyncio.run(run_events(service, session["id"], "读一下文章"))
    deltas = [event["text"] for event in events if event["type"] == "delta"]
    assert deltas == ["我来读", "一下。", "全部读", "完了。"]
    assert "".join(deltas) == "我来读一下。全部读完了。"
    assert events[-1] == {"type": "done"}
    stored = service.get_session(session["id"])
    assert stored["messages"][1]["content"] == "我来读一下。"
    assert stored["messages"][-1]["content"] == "全部读完了。"


def test_stream_reply_emits_unstreamed_remainder_and_falls_back_to_content(tmp_path):
    config, db = database(tmp_path)

    class PartialStreamProvider(DemoLLMProvider):
        async def chat_tools(self, messages, tools, *, on_delta=None):
            if on_delta is not None:
                assert await on_delta("前半") is None
            return ChatResult(content="前半后半")

    class SilentStreamProvider(DemoLLMProvider):
        async def chat_tools(self, messages, tools, *, on_delta=None):
            return ChatResult(content="整段回复")

    partial = AgentService(db, config, provider=PartialStreamProvider())
    session = partial.create_session()
    events = asyncio.run(run_events(partial, session["id"], "继续"))
    deltas = [event["text"] for event in events if event["type"] == "delta"]
    assert deltas == ["前半", "后半"]
    assert partial.get_session(session["id"])["messages"][-1]["content"] == "前半后半"

    silent = AgentService(db, config, provider=SilentStreamProvider())
    session = silent.create_session()
    events = asyncio.run(run_events(silent, session["id"], "你好"))
    deltas = [event["text"] for event in events if event["type"] == "delta"]
    assert deltas == ["整段回复"]
    assert events[-1] == {"type": "done"}


def test_stream_reply_stops_on_cancel_between_streamed_chunks(tmp_path):
    config, db = database(tmp_path)
    state = {"cancel": False}

    class CancellingProvider(DemoLLMProvider):
        async def chat_tools(self, messages, tools, *, on_delta=None):
            assert on_delta is not None
            await on_delta("开头")
            await asyncio.sleep(0.05)
            state["cancel"] = True
            await on_delta("不应该显示")
            return ChatResult(content="开头不应该显示")

    service = AgentService(db, config, provider=CancellingProvider())
    session = service.create_session()
    events = asyncio.run(
        run_events(
            service,
            session["id"],
            "开始",
            should_cancel=lambda: state["cancel"],
        )
    )
    assert events == [
        {"type": "delta", "text": "开头"},
        {"type": "cancelled"},
    ]
    stored = service.get_session(session["id"])
    assert [message["role"] for message in stored["messages"]] == ["user"]


def test_system_prompt_injects_linked_article_preview(tmp_path):
    config, db = database(tmp_path)
    articles = ArticleService(db)
    article = articles.create("长文标题", "雨" * 3000)
    chapter = articles.add_chapter(article["id"], "第一章 开端", "章节正文")
    assert chapter is not None
    provider = ScriptedProvider([ChatResult(content="好的。")])
    service = AgentService(db, config, provider=provider)
    session = service.create_session(article_id=article["id"])
    asyncio.run(run_events(service, session["id"], "看看这篇文章"))
    system = provider.seen[0][0]
    assert system["role"] == "system"
    prompt = system["content"]
    assert "长文标题" in prompt
    assert "第一章 开端" in prompt
    assert f"chapter_id={chapter['id']}" in prompt
    assert "read_article" in prompt and "read_chapter" in prompt
    assert "append_to_article" in prompt
    assert prompt.count("雨") == 1199
    assert "雨" * 1200 not in prompt

    no_article = service._system_prompt({"article_id": None})
    assert no_article.startswith(SYSTEM_PROMPT)
    assert "Linked article" not in no_article
    assert "Preview" not in no_article


def test_system_prompt_reports_live_image_backend_status(tmp_path):
    config, db = database(tmp_path)
    service = AgentService(db, config)
    available = service._system_prompt({"article_id": None})
    assert "Current image backend status" in available
    assert "available - demo" in available

    config.image = config.image.model_copy(update={"provider": "none", "auto_detect": False})
    disabled = service._system_prompt({"article_id": None})
    assert "disabled - no local ComfyUI" in disabled


def test_linked_article_without_body_previews_first_chapter(tmp_path):
    config, db = database(tmp_path)
    articles = ArticleService(db)
    article = articles.create("只有章节", "")
    chapter = articles.add_chapter(article["id"], "序章", "第一章的正文内容")
    provider = ScriptedProvider([ChatResult(content="好的。")])
    service = AgentService(db, config, provider=provider)
    prompt = service._system_prompt({"article_id": article["id"]})
    assert "只有章节" in prompt
    assert "序章" in prompt
    assert "第一章的正文内容" in prompt
    assert f"chapter_id={chapter['id']}" in prompt
