"""Tool-calling provider tests using local mock transports only."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from storyloom.config import LLMConfig
from storyloom.providers.base import ChatResult, ToolCall, parse_tool_arguments
from storyloom.providers.errors import ProviderFailure
from storyloom.providers.llm.anthropic import AnthropicProvider
from storyloom.providers.llm.demo import DemoLLMProvider
from storyloom.providers.llm.openai_compat import OpenAICompatibleProvider

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_article",
            "description": "Read an article.",
            "parameters": {
                "type": "object",
                "properties": {"article_id": {"type": "integer"}},
            },
        },
    }
]


def openai_provider(handler):
    config = LLMConfig(
        provider="openai_compatible",
        base_url="http://local",
        model="generic-model",
        api_key_env="TEST_STORYLOOM_KEY",
    )
    provider = OpenAICompatibleProvider(config)
    headers = provider._headers()
    provider._client = lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://local", headers=headers
    )
    return provider


def test_parse_tool_arguments_is_tolerant():
    assert parse_tool_arguments({"a": 1}) == {"a": 1}
    assert parse_tool_arguments('{"a": 1}') == {"a": 1}
    assert parse_tool_arguments("") == {}
    assert parse_tool_arguments("not-json") == {"_raw_arguments": "not-json"}
    assert parse_tool_arguments("[1, 2]") == {"_raw_arguments": "[1, 2]"}
    assert parse_tool_arguments(None) == {}


def test_openai_chat_tools_parses_tool_calls_and_arguments():
    seen = {}

    def handler(request):
        seen["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": "Let me read it.",
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "read_article",
                                        "arguments": '{"article_id": 3}',
                                    },
                                },
                                {
                                    "id": "call_2",
                                    "type": "function",
                                    "function": {"name": "list_articles", "arguments": "not-json"},
                                },
                                {
                                    "id": "call_3",
                                    "type": "function",
                                    "function": {"name": ""},
                                },
                            ],
                        }
                    }
                ]
            },
        )

    provider = openai_provider(handler)
    result = asyncio.run(provider.chat_tools([{"role": "user", "content": "read"}], TOOLS))
    assert isinstance(result, ChatResult)
    assert result.content == "Let me read it."
    assert [call.name for call in result.tool_calls] == ["read_article", "list_articles"]
    assert result.tool_calls[0].arguments == {"article_id": 3}
    assert result.tool_calls[1].arguments == {"_raw_arguments": "not-json"}
    assert seen["payload"]["tools"] == TOOLS
    assert seen["payload"]["stream"] is False
    assert seen["payload"]["messages"] == [{"role": "user", "content": "read"}]


def test_openai_chat_tools_plain_content_and_errors():
    def plain(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": "done"}}]})

    result = asyncio.run(openai_provider(plain).chat_tools([], []))
    assert result.content == "done"
    assert result.tool_calls == []

    failing = openai_provider(lambda request: httpx.Response(401, text="secret body"))
    with pytest.raises(ProviderFailure) as error:
        asyncio.run(failing.chat_tools([{"role": "user", "content": "hi"}], TOOLS))
    assert error.value.kind == "auth"
    assert "secret body" not in str(error.value)


def test_anthropic_chat_tools_converts_messages_and_parses_blocks(monkeypatch):
    seen = {}

    def handler(request):
        seen["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "content": [
                    {"type": "text", "text": "Sure."},
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "read_article",
                        "input": {"article_id": 7},
                    },
                ]
            },
        )

    original = httpx.AsyncClient

    def factory(**kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return original(**kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", factory)
    config = LLMConfig(
        provider="anthropic",
        base_url="http://local",
        model="generic-claude",
        api_key_env="TEST_STORYLOOM_KEY",
    )
    provider = AnthropicProvider(config)
    messages = [
        {"role": "system", "content": "system prompt"},
        {"role": "user", "content": "hello"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "read_article", "arguments": '{"article_id": 1}'},
                }
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "call_1",
            "name": "read_article",
            "content": '{"article": {}}',
        },
        {
            "role": "tool",
            "tool_call_id": "call_2",
            "name": "list_articles",
            "content": '{"articles": []}',
        },
    ]
    result = asyncio.run(provider.chat_tools(messages, TOOLS))
    payload = seen["payload"]
    assert payload["system"] == "system prompt"
    assert payload["stream"] is False
    assert payload["tools"] == [
        {
            "name": "read_article",
            "description": "Read an article.",
            "input_schema": TOOLS[0]["function"]["parameters"],
        }
    ]
    assert payload["messages"][0] == {
        "role": "user",
        "content": [{"type": "text", "text": "hello"}],
    }
    assert payload["messages"][1]["role"] == "assistant"
    assert payload["messages"][1]["content"][0]["type"] == "tool_use"
    assert payload["messages"][1]["content"][0]["input"] == {"article_id": 1}
    tool_results = payload["messages"][2]["content"]
    assert [block["type"] for block in tool_results] == ["tool_result", "tool_result"]
    assert tool_results[0]["tool_use_id"] == "call_1"
    assert tool_results[1]["tool_use_id"] == "call_2"
    assert result == ChatResult(
        content="Sure.",
        tool_calls=[ToolCall(id="toolu_1", name="read_article", arguments={"article_id": 7})],
    )


def test_anthropic_chat_tools_error_mapping(monkeypatch):
    def handler(request):
        return httpx.Response(429, text="slow down")

    original = httpx.AsyncClient

    def factory(**kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return original(**kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", factory)
    provider = AnthropicProvider(
        LLMConfig(provider="anthropic", base_url="http://local", model="generic-claude")
    )
    with pytest.raises(ProviderFailure) as error:
        asyncio.run(provider.chat_tools([{"role": "user", "content": "hi"}], []))
    assert error.value.kind == "rate_limit"


def test_demo_chat_tools_chain_and_plain_reply():
    provider = DemoLLMProvider()
    plain = asyncio.run(provider.chat_tools([{"role": "user", "content": "你好"}], TOOLS))
    assert plain.tool_calls == []
    assert "StoryLoom" in plain.content
    first = asyncio.run(provider.chat_tools([{"role": "user", "content": "给这段文字配图"}], TOOLS))
    assert [call.name for call in first.tool_calls] == ["list_articles"]
    messages = [
        {"role": "user", "content": "配图"},
        {"role": "assistant", "content": "", "tool_calls": []},
        {
            "role": "tool",
            "name": "list_articles",
            "tool_call_id": "demo_call_1",
            "content": json.dumps({"articles": [{"id": 5, "title": "T"}]}),
        },
    ]
    second = asyncio.run(provider.chat_tools(messages, TOOLS))
    assert second.tool_calls[0].name == "read_article"
    assert second.tool_calls[0].arguments == {"article_id": 5}
    characters = asyncio.run(provider.chat_tools([{"role": "user", "content": "看看角色"}], TOOLS))
    assert characters.tool_calls[0].name == "list_characters"
    search = asyncio.run(provider.chat_tools([{"role": "user", "content": "帮我搜索一下"}], TOOLS))
    assert search.tool_calls[0].name == "search_articles"


def test_openai_chat_tools_streaming_parses_text_and_tool_fragments():
    seen = {}

    def handler(request):
        seen["payload"] = json.loads(request.content)
        events = [
            {"choices": [{"delta": {"content": "Let "}}]},
            {"choices": [{"delta": {"content": "me read."}}]},
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "read_article",
                                        "arguments": '{"article_id":',
                                    },
                                }
                            ]
                        }
                    }
                ]
            },
            {
                "choices": [
                    {"delta": {"tool_calls": [{"index": 0, "function": {"arguments": " 3}"}}]}}
                ]
            },
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 1,
                                    "id": "call_2",
                                    "type": "function",
                                    "function": {"name": "list_articles", "arguments": "{}"},
                                }
                            ]
                        }
                    }
                ]
            },
        ]
        body = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
        body += "data: [DONE]\n\n"
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    provider = openai_provider(handler)
    deltas: list[str] = []

    async def scenario():
        async def on_delta(chunk: str) -> None:
            deltas.append(chunk)

        return await provider.chat_tools(
            [{"role": "user", "content": "read"}], TOOLS, on_delta=on_delta
        )

    result = asyncio.run(scenario())
    assert seen["payload"]["stream"] is True
    assert seen["payload"]["tools"] == TOOLS
    assert deltas == ["Let ", "me read."]
    assert result.content == "".join(deltas)
    assert [call.name for call in result.tool_calls] == ["read_article", "list_articles"]
    assert result.tool_calls[0].id == "call_1"
    assert result.tool_calls[0].arguments == {"article_id": 3}
    assert result.tool_calls[1].id == "call_2"
    assert result.tool_calls[1].arguments == {}


def test_openai_chat_tools_streaming_sync_callback_and_json_fallback():
    def sse(request):
        return httpx.Response(
            200,
            text='data: {"choices":[{"delta":{"content":"hi"}}]}\n\ndata: [DONE]\n\n',
            headers={"content-type": "text/event-stream"},
        )

    chunks: list[str] = []
    result = asyncio.run(openai_provider(sse).chat_tools([], [], on_delta=chunks.append))
    assert chunks == ["hi"]
    assert result.content == "hi"
    assert result.tool_calls == []

    def plain_json(request):
        assert json.loads(request.content)["stream"] is True
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "plain"}}]},
            headers={"content-type": "application/json"},
        )

    chunks = []
    result = asyncio.run(openai_provider(plain_json).chat_tools([], TOOLS, on_delta=chunks.append))
    assert chunks == ["plain"]
    assert result.content == "plain"


def test_openai_chat_tools_streaming_error_mapping():
    provider = openai_provider(lambda request: httpx.Response(429, text="slow down"))

    async def scenario():
        await provider.chat_tools(
            [{"role": "user", "content": "hi"}], TOOLS, on_delta=lambda chunk: None
        )

    with pytest.raises(ProviderFailure) as error:
        asyncio.run(scenario())
    assert error.value.kind == "rate_limit"


def test_demo_and_anthropic_chat_tools_accept_optional_on_delta(monkeypatch):
    chunks: list[str] = []
    demo = DemoLLMProvider()
    result = asyncio.run(
        demo.chat_tools([{"role": "user", "content": "你好"}], TOOLS, on_delta=chunks.append)
    )
    assert result.tool_calls == []
    assert "StoryLoom" in result.content

    def handler(request):
        return httpx.Response(200, json={"content": [{"type": "text", "text": "Sure."}]})

    original = httpx.AsyncClient

    def factory(**kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return original(**kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", factory)
    provider = AnthropicProvider(
        LLMConfig(provider="anthropic", base_url="http://local", model="generic-claude")
    )
    result = asyncio.run(
        provider.chat_tools([{"role": "user", "content": "hi"}], TOOLS, on_delta=lambda chunk: None)
    )
    assert result.content == "Sure."
    assert result.tool_calls == []
