"""Agent service, tool execution, and demo chain tests."""

from __future__ import annotations

import asyncio
import json

import pytest

from storyloom.db import Database
from storyloom.demo import seed_demo
from storyloom.providers.base import ChatResult, ToolCall
from storyloom.providers.llm.demo import DemoLLMProvider
from storyloom.services.agent import AgentService, AgentToolbox
from storyloom.services.characters import CharacterService
from tests.test_bootstrap import demo_config


def database(tmp_path):
    config = demo_config(tmp_path)
    db = Database(config.data_dir)
    db.initialize()
    seed_demo(db)
    return config, db


async def run_events(service, session_id, content, **kwargs):
    return [event async for event in service.stream_reply(session_id, content, **kwargs)]


class ScriptedProvider(DemoLLMProvider):
    """Return pre-scripted tool-call replies; optionally call a function with messages."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.seen = []

    async def chat_tools(self, messages, tools):
        self.seen.append(list(messages))
        if not self.replies:
            return ChatResult(content="finished")
        reply = self.replies.pop(0)
        if callable(reply):
            return reply(messages)
        return reply


def tool_names(events):
    return [event["name"] for event in events if event["type"] == "tool_call"]


def test_demo_agent_chain_creates_prompts_and_images(tmp_path):
    config, db = database(tmp_path)
    service = AgentService(db, config)
    session = service.create_session(article_id=1)
    events = asyncio.run(run_events(service, session["id"], "给这篇文章配一张插画"))
    names = tool_names(events)
    assert names == [
        "list_articles",
        "read_article",
        "list_style_templates",
        "draft_image_prompts",
        "generate_images",
    ]
    assert events[-1]["type"] == "done"
    assert any(event["type"] == "delta" for event in events)
    results = [event for event in events if event["type"] == "tool_result"]
    assert all(event["ok"] for event in results)
    images = next(event for event in results if event["name"] == "generate_images")["result"]
    assert len(images["images"]) == 2
    assert all(item["status"] == "completed" for item in images["images"])
    assert len(db.fetch_all("SELECT * FROM images")) == 2
    assert len(db.fetch_all("SELECT * FROM prompt_runs")) == 1
    stored = service.get_session(session["id"])
    assert stored["title"] == "给这篇文章配一张插画"
    assert stored["article_id"] == 1
    roles = [message["role"] for message in stored["messages"]]
    assert roles[0] == "user"
    assert roles.count("tool") == 5
    assert roles[-1] == "assistant"
    tool_rows = [message for message in stored["messages"] if message["role"] == "tool"]
    assert all(row["tool_ok"] for row in tool_rows)
    assert isinstance(tool_rows[-1]["tool_result"], dict)
    assert isinstance(tool_rows[-1]["tool_args"], dict)


def test_agent_writes_articles_and_feeds_history(tmp_path):
    config, db = database(tmp_path)
    provider = ScriptedProvider(
        [
            ChatResult(
                tool_calls=[
                    ToolCall(
                        id="c1",
                        name="create_article",
                        arguments={"title": "雨夜来信", "content": "第一行。"},
                    )
                ]
            ),
            lambda messages: ChatResult(
                tool_calls=[
                    ToolCall(
                        id="c2",
                        name="read_article",
                        arguments={
                            "article_id": json.loads(messages[-1]["content"])["article"]["id"]
                        },
                    )
                ]
            ),
            ChatResult(tool_calls=[ToolCall(id="c3", name="read_article", arguments={})]),
            ChatResult(tool_calls=[ToolCall(id="c4", name="list_characters", arguments={})]),
            ChatResult(content="已完成: 新建文章并读取。"),
        ]
    )
    service = AgentService(db, config, provider=provider)
    session = service.create_session()
    events = asyncio.run(run_events(service, session["id"], "写一篇雨夜来信"))
    assert events[-1] == {"type": "done"}
    results = {event["id"]: event for event in events if event["type"] == "tool_result"}
    assert results["c1"]["ok"] is True
    created_id = results["c1"]["result"]["article"]["id"]
    assert results["c2"]["ok"] is True
    assert results["c2"]["result"]["article"]["title"] == "雨夜来信"
    assert results["c3"]["ok"] is False
    assert "article_id" in results["c3"]["result"]["error"]
    assert results["c4"]["ok"] is True
    article = db.fetch_one("SELECT * FROM articles WHERE id = ?", (created_id,))
    assert article["content"] == "第一行。"
    assert events[-2] == {"type": "delta", "text": "已完成: 新建文章并读取。"}
    # The second model call saw the assistant tool call plus the tool result.
    second_call = provider.seen[1]
    assert second_call[-2]["role"] == "assistant"
    assert second_call[-2]["tool_calls"][0]["function"]["name"] == "create_article"
    assert second_call[-1]["role"] == "tool"
    # Later calls replay earlier tool calls/results in order.
    later_roles = [message["role"] for message in provider.seen[2]]
    assert later_roles.count("tool") >= 2
    stored = service.get_session(session["id"])
    assert stored["title"] == "写一篇雨夜来信"
    assert stored["messages"][-1]["content"] == "已完成: 新建文章并读取。"


def test_agent_unknown_tool_and_max_steps_are_reported(tmp_path, monkeypatch):
    config, db = database(tmp_path)
    provider = ScriptedProvider(
        [
            ChatResult(tool_calls=[ToolCall(id="c1", name="not_a_tool", arguments={})]),
            ChatResult(content="收到了错误。"),
        ]
    )
    service = AgentService(db, config, provider=provider)
    session = service.create_session()
    events = asyncio.run(run_events(service, session["id"], "试试未知工具"))
    result = next(event for event in events if event["type"] == "tool_result")
    assert result["ok"] is False
    assert "Unknown tool" in result["result"]["error"]
    assert events[-1] == {"type": "done"}

    monkeypatch.setattr("storyloom.services.agent.MAX_AGENT_STEPS", 2)
    looping = ScriptedProvider(
        [ChatResult(tool_calls=[ToolCall(id="x1", name="list_articles", arguments={})])] * 2
    )
    service = AgentService(db, config, provider=looping)
    session = service.create_session()
    events = asyncio.run(run_events(service, session["id"], "一直调用工具"))
    assert events[-2]["type"] == "error"
    assert events[-2]["kind"] == "agent"
    assert events[-1] == {"type": "done"}


def test_agent_cancellation_and_empty_message(tmp_path):
    config, db = database(tmp_path)
    provider = ScriptedProvider([ChatResult(content="never")])
    service = AgentService(db, config, provider=provider)
    session = service.create_session()
    events = asyncio.run(run_events(service, session["id"], "取消我", should_cancel=lambda: True))
    assert events == [{"type": "cancelled"}]
    assert provider.seen == []
    with pytest.raises(ValueError, match="Session not found"):
        asyncio.run(run_events(service, 9999, "hello"))
    with pytest.raises(ValueError, match="must not be empty"):
        asyncio.run(run_events(service, session["id"], "   "))


def test_agent_session_crud_and_validation(tmp_path):
    config, db = database(tmp_path)
    service = AgentService(db, config)
    session = service.create_session("初始标题", 1)
    assert session["title"] == "初始标题"
    assert session["article_id"] == 1
    assert session["messages"] == []
    assert service.list_sessions()[0]["id"] == session["id"]
    assert service.get_session(9999) is None
    with pytest.raises(ValueError, match="Article not found"):
        service.create_session("x", 9999)
    renamed = service.rename_session(session["id"], "新标题")
    assert renamed["title"] == "新标题"
    with pytest.raises(ValueError):
        service.rename_session(session["id"], "  ")
    assert service.delete_session(session["id"]) is True
    assert service.delete_session(session["id"]) is False
    assert db.fetch_all("SELECT * FROM agent_messages") == []
    assert service.list_sessions() == []


def test_auto_title_from_first_message(tmp_path):
    config, db = database(tmp_path)
    provider = ScriptedProvider([ChatResult(content="好的。")])
    service = AgentService(db, config, provider=provider)
    session = service.create_session("")
    asyncio.run(run_events(service, session["id"], "  第一行   标题  \n第二行"))
    stored = service.get_session(session["id"])
    assert stored["title"] == "第一行 标题 第二行"
    assert stored["messages"][0]["role"] == "user"
    assert stored["messages"][1]["content"] == "好的。"


def test_migration_adds_agent_tables(tmp_path):
    database_path = tmp_path / "data"
    db = Database(database_path)
    db.initialize()
    version = db.fetch_one("PRAGMA user_version")
    assert version["user_version"] == 6
    names = {
        row["name"] for row in db.fetch_all("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert {"agent_sessions", "agent_messages"} <= names


def test_toolbox_article_and_character_tools(tmp_path):
    config, db = database(tmp_path)
    toolbox = AgentToolbox(db, config, DemoLLMProvider())

    def run(name, arguments):
        return asyncio.run(toolbox.execute(name, arguments))

    listed = run("list_articles", {})
    assert listed["articles"][0]["id"] == 1
    searched = run("search_articles", {"query": "Bellweather", "limit": 5})
    assert searched["articles"]
    article = run("read_article", {"article_id": 1})["article"]
    assert "Bellweather" in article["title"]
    assert article["chapters"]
    created = run("create_article", {"title": "新文章", "content": "正文"})["article"]
    updated = run(
        "update_article", {"article_id": created["id"], "title": "改名", "content": "新正文"}
    )["article"]
    assert updated["title"] == "改名"
    chapter = run(
        "add_chapter", {"article_id": created["id"], "title": "第一章", "content": "章节正文"}
    )["chapter"]
    assert chapter["position"] == 0
    chapter = run("update_chapter", {"chapter_id": chapter["id"], "content": "改过的章节"})
    assert (
        db.fetch_one("SELECT content FROM chapters WHERE id = ?", (chapter["chapter"]["id"],))[
            "content"
        ]
        == "改过的章节"
    )
    assert (
        db.fetch_one("SELECT content FROM articles WHERE id = ?", (created["id"],))["content"]
        == "新正文"
    )

    characters = CharacterService(db)
    first = characters.create({"name": "蓝晞", "role": "主角"})
    second = characters.create({"name": "蓝晓", "role": "妹妹"})
    characters.create_relation(
        {"source_id": second["id"], "target_id": first["id"], "label": "双胞胎妹妹"}
    )
    listed_characters = run("list_characters", {"query": "蓝"})["characters"]
    assert {item["name"] for item in listed_characters} == {"蓝晞", "蓝晓"}
    network = run("get_character_network", {})
    assert len(network["nodes"]) == 2
    assert network["edges"][0]["label"] == "双胞胎妹妹"
    styles = run("list_style_templates", {})["styles"]
    assert any(style["id"] == "soft-anime" for style in styles)

    with pytest.raises(ValueError, match="was not found"):
        run("read_article", {"article_id": 9999})
    with pytest.raises(ValueError, match="Provide"):
        run("update_article", {"article_id": created["id"]})
    with pytest.raises(ValueError, match="Unknown tool"):
        run("no_such_tool", {})
    with pytest.raises(ValueError, match="Missing required argument"):
        run("read_article", {})


def test_toolbox_prompt_and_image_tools(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "storyloom.providers.image.detect.detect_local_image_backend", lambda **_: None
    )
    config, db = database(tmp_path)
    toolbox = AgentToolbox(db, config, DemoLLMProvider())

    def run(name, arguments):
        return asyncio.run(toolbox.execute(name, arguments))

    drafted = run(
        "draft_image_prompts",
        {"source": "Rain on the platform.", "style_id": "soft-anime", "scene_count": 2},
    )
    assert drafted["run_id"] >= 1
    assert len(drafted["items"]) == 2
    assert drafted["items"][0]["final_positive"]
    rendered = run("generate_images", {"run_id": drafted["run_id"]})
    assert len(rendered["images"]) == 2
    assert rendered["failed"] == []
    selective = run(
        "generate_images",
        {"run_id": drafted["run_id"], "item_ids": [drafted["items"][0]["id"], 9999]},
    )
    assert len(selective["images"]) == 1
    assert selective["failed"][0]["prompt_item_id"] == 9999
    listed = run("list_images", {"limit": 2})["images"]
    assert len(listed) == 2
    with pytest.raises(ValueError, match="Supported sizes"):
        run(
            "draft_image_prompts",
            {"source": "x", "style_id": "soft-anime", "width": 500, "height": 500},
        )
    with pytest.raises(ValueError, match="Style"):
        run("draft_image_prompts", {"source": "x", "style_id": "missing-style"})
    with pytest.raises(ValueError, match="was not found"):
        run("generate_images", {"run_id": 9999})

    disabled = config.model_copy(deep=True)
    disabled.image.provider = "none"
    disabled_toolbox = AgentToolbox(db, disabled, DemoLLMProvider())
    with pytest.raises(ValueError, match="disabled"):
        asyncio.run(disabled_toolbox.execute("generate_images", {"run_id": drafted["run_id"]}))


def test_toolbox_web_search_uses_search_snippets(tmp_path, monkeypatch):
    config, db = database(tmp_path)

    async def fake_search(query):
        assert query == "乐正绫 昵称"
        return ["天依指洛天依", "阿绫指乐正绫"]

    monkeypatch.setattr("storyloom.services.agent.search_nicknames", fake_search)
    toolbox = AgentToolbox(db, config, DemoLLMProvider())
    result = asyncio.run(toolbox.execute("web_search", {"query": "乐正绫 昵称"}))
    assert result["snippets"] == ["天依指洛天依", "阿绫指乐正绫"]
