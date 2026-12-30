import asyncio
import json

import httpx
import pytest

from storyloom.config import LLMConfig
from storyloom.providers.errors import ProviderFailure, map_http_status
from storyloom.providers.llm.anthropic import AnthropicProvider
from storyloom.providers.llm.openai_compat import OpenAICompatibleProvider
from storyloom.providers.llm.registry import create_llm


def collect(stream):
    async def run():
        result = await stream
        if isinstance(result, str):
            return result
        return "".join([token async for token in result])

    return asyncio.run(run())


def openai_provider(handler, **overrides):
    values = {
        "provider": "openai_compatible",
        "base_url": "http://local",
        "model": "generic-model",
        "api_key_env": "TEST_STORYLOOM_KEY",
    }
    values.update(overrides)
    provider = OpenAICompatibleProvider(LLMConfig(**values))
    headers = provider._headers()
    provider._client = lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://local", headers=headers
    )
    return provider


def test_openai_health_models_headers_and_nonstream(monkeypatch):
    monkeypatch.setenv("TEST_STORYLOOM_KEY", "fake-test-key")
    seen = {}

    def handler(request):
        seen[request.url.path] = request
        if request.url.path == "/models":
            return httpx.Response(200, json={"data": [{"id": "model-a"}, {"id": "model-b"}]})
        payload = json.loads(request.content)
        assert payload["stream"] is False
        return httpx.Response(200, json={"choices": [{"message": {"content": "safe output"}}]})

    provider = openai_provider(handler, chat_path="/custom/chat")
    assert asyncio.run(provider.health())["ok"] is True
    assert asyncio.run(provider.list_models()) == ["model-a", "model-b"]
    result = collect(provider.chat([{"role": "user", "content": "hello"}], stream=False))
    assert result == "safe output"
    request = seen["/custom/chat"]
    assert request.headers["authorization"] == "Bearer fake-test-key"
    assert "fake-test-key" not in result


def test_openai_sse_stream_and_json():
    def handler(request):
        if request.url.path == "/models":
            return httpx.Response(200, json={"data": []})
        if json.loads(request.content)["stream"]:
            body = (
                'data: {"choices":[{"delta":{"content":"Hello "}}]}\n\n'
                'data: {"choices":[{"delta":{"content":"world"}}]}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(200, text=body)
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})

    provider = openai_provider(handler)
    assert collect(provider.chat([{"role": "user", "content": "hello"}])) == "Hello world"
    assert asyncio.run(provider.chat_json([], {"type": "object"})) == {"ok": True}


@pytest.mark.parametrize(
    ("status", "kind"),
    [(401, "auth"), (403, "auth"), (404, "not_found"), (429, "rate_limit"), (500, "http")],
)
def test_openai_safe_http_errors(status, kind):
    provider = openai_provider(
        lambda request: httpx.Response(status, text="private provider detail")
    )
    if status == 404:
        assert asyncio.run(provider.health())["models_endpoint"] is False
    else:
        result = asyncio.run(provider.health())
        assert result["ok"] is False
        assert result["kind"] == kind
        assert "private provider detail" not in str(result)
    with pytest.raises(ProviderFailure) as error:
        asyncio.run(provider.list_models())
    assert error.value.kind == kind
    assert "private provider detail" not in str(error.value)
    assert map_http_status(status).kind == kind


def test_openai_custom_auth_header_and_network_error(monkeypatch):
    monkeypatch.setenv("TEST_STORYLOOM_KEY", "not-a-real-secret")
    provider = openai_provider(
        lambda request: httpx.Response(200, json={"data": []}), auth_header="X-API-Key"
    )
    asyncio.run(provider.list_models())
    failing = openai_provider(lambda request: (_ for _ in ()).throw(httpx.ConnectError("offline")))
    result = asyncio.run(failing.health())
    assert result["kind"] == "connection"


def test_anthropic_health_models_nonstream_stream_and_json(monkeypatch):
    monkeypatch.setenv("TEST_STORYLOOM_KEY", "fake-anthropic-key")
    seen = []

    def handler(request):
        seen.append(request)
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "generic-claude"}]})
        if json.loads(request.content)["stream"]:
            return httpx.Response(
                200,
                text='data: {"type":"content_block_delta","delta":{"text":"streamed"}}\n\n',
            )
        return httpx.Response(200, json={"content": [{"type": "text", "text": '{"ok": true}'}]})

    config = LLMConfig(
        provider="anthropic",
        base_url="http://local",
        model="generic-claude",
        api_key_env="TEST_STORYLOOM_KEY",
    )
    provider = AnthropicProvider(config)
    provider_client = lambda **kwargs: original_client(  # noqa: E731
        transport=httpx.MockTransport(handler), **kwargs
    )
    original_client = httpx.AsyncClient
    httpx.AsyncClient = provider_client
    try:
        assert asyncio.run(provider.health())["ok"] is True
        assert asyncio.run(provider.list_models()) == ["generic-claude"]
        assert (
            collect(
                provider.chat(
                    [{"role": "system", "content": "system"}, {"role": "user", "content": "user"}],
                    stream=False,
                )
            )
            == '{"ok": true}'
        )
        assert collect(provider.chat([{"role": "user", "content": "user"}])) == "streamed"
        assert asyncio.run(provider.chat_json([], {})) == {"ok": True}
    finally:
        httpx.AsyncClient = original_client
    assert any(request.headers.get("x-api-key") == "fake-anthropic-key" for request in seen)


def test_provider_registry():
    assert create_llm(LLMConfig(provider="demo")).__class__.__name__ == "DemoLLMProvider"
    assert create_llm(LLMConfig(provider="anthropic")).__class__.__name__ == "AnthropicProvider"
    assert (
        create_llm(LLMConfig(provider="openai_compatible")).__class__.__name__
        == "OpenAICompatibleProvider"
    )
