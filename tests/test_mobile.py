# ruff: noqa: RUF001
"""Mobile (LAN) companion tests: auth, reused routes, no images, outfit, LLM, LOFTER, lifecycle."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import socket
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from storyloom.desktop.config import desktop_config
from storyloom.lofter.errors import LofterError, LofterNotLoggedInError
from storyloom.mobile import MOBILE_DISABLED_TOOLS, MobileSyncService, create_mobile_app
from storyloom.mobile.auth import domain_for_path, is_private_client, token_matches
from storyloom.mobile.constants import MOBILE_MAX_PORT_ATTEMPTS
from storyloom.native.runtime import NativeRuntime
from storyloom.providers.base import ChatResult, LLMProvider, ToolCall
from storyloom.services.agent import DISABLED_TOOL_RESULT, AgentService
from storyloom.services.images import ImageService

TOKEN_HEADER = "X-StoryLoom-Token"


# ---------------------------------------------------------------------------
# fixtures / helpers
# ---------------------------------------------------------------------------
@pytest.fixture()
def runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.delenv("STORYLOOM_LLM_API_KEY", raising=False)
    config = desktop_config(demo=True)
    config.app.data_dir = str(tmp_path / "data")
    config.app.demo_mode = True
    config.llm.provider = "demo"
    config.llm.model = "local-demo"
    config.source_path = tmp_path / "config.toml"
    rt = NativeRuntime(config)
    try:
        yield rt
    finally:
        rt.close()


@pytest.fixture()
def service(runtime: NativeRuntime):
    notified: list[str] = []
    svc = MobileSyncService(runtime, notify=notified.append, autostart=False)
    runtime.mobile_sync = svc
    svc.notified = notified  # type: ignore[attr-defined]
    try:
        yield svc
    finally:
        svc.stop()


@pytest.fixture()
def client(runtime: NativeRuntime, service: MobileSyncService):
    app = create_mobile_app(runtime, service=service)
    with TestClient(app, client=("127.0.0.1", 50000)) as test_client:
        yield test_client


@pytest.fixture()
def headers(service: MobileSyncService) -> dict[str, str]:
    return {TOKEN_HEADER: service.token}


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _loopback_service(runtime: NativeRuntime) -> MobileSyncService:
    svc = MobileSyncService(runtime, autostart=False)
    svc._state["bind"] = "127.0.0.1"
    svc._state["port"] = _free_port()
    svc._save_state()
    return svc


def _png_bytes() -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), (120, 140, 200)).save(buffer, format="PNG")
    return buffer.getvalue()


def _wait(predicate, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


# ---------------------------------------------------------------------------
# auth / network guard
# ---------------------------------------------------------------------------
def test_private_client_and_token_helpers():
    for host in (
        "127.0.0.1",
        "10.0.0.5",
        "172.16.3.4",
        "172.31.255.1",
        "192.168.1.20",
        "169.254.10.2",
        "::1",
        "fe80::1",
        "fd12:3456::1",
        "::ffff:192.168.1.9",
    ):
        assert is_private_client(host) is True, host
    for host in ("8.8.8.8", "1.1.1.1", "172.32.0.1", "example.com", "testclient", "", None):
        assert is_private_client(host) is False, host
    assert token_matches("abc", "abc") is True
    assert token_matches("abc", "abd") is False
    assert token_matches("", "x") is False
    assert token_matches("abc", None) is False
    assert domain_for_path("GET", "/api/articles") is None
    assert domain_for_path("POST", "/api/articles") == "articles"
    assert domain_for_path("PATCH", "/api/articles/3") == "articles"
    assert domain_for_path("PATCH", "/api/characters/3") == "characters"
    assert domain_for_path("POST", "/api/characters") == "characters"
    assert domain_for_path("POST", "/api/characters/relations") == "relations"
    assert domain_for_path("POST", "/api/characters/relations/extract") == "relations"
    assert domain_for_path("POST", "/api/promptlab/generate") == "prompts"
    assert domain_for_path("POST", "/api/agent/sessions/1/messages") == "agent"
    assert domain_for_path("POST", "/api/mobile/llm") == "settings"
    assert domain_for_path("POST", "/api/mobile/llm/test") is None
    assert domain_for_path("POST", "/api/mobile/llm/models") is None
    assert domain_for_path("POST", "/api/mobile/lofter/drafts/import") == "lofter"
    assert domain_for_path("POST", "/api/mobile/outfit") is None
    assert domain_for_path("DELETE", "/api/articles/1") == "articles"


def test_auth_private_network_guard_and_no_image_routes(runtime, service):
    app = create_mobile_app(runtime, service=service)
    local = TestClient(app, client=("127.0.0.1", 50000), follow_redirects=False)
    remote = TestClient(app, client=("8.8.8.8", 40000))
    token_headers = {TOKEN_HEADER: service.token}

    ping = local.get("/api/mobile/ping")
    assert ping.status_code == 200
    assert ping.json()["ok"] is True and ping.json()["name"] == "StoryLoom Mobile"

    assert local.get("/api/mobile/info").status_code == 401
    bad = local.get("/api/mobile/info", headers={TOKEN_HEADER: "wrong-token"})
    assert bad.status_code == 401
    assert "令牌" in bad.json()["detail"]
    # query-parameter token is accepted as well (used by <img> and QR links)
    assert local.get("/api/mobile/info?token=" + service.token).status_code == 200
    ok = local.get("/api/mobile/info", headers=token_headers)
    assert ok.status_code == 200
    info = ok.json()
    assert info["mobile"] is True
    assert info["features"]["images"] is False
    assert info["features"]["mobile"] is True
    assert info["features"]["outfit"] is True
    assert info["llm"]["provider"] == "demo"

    # non-private clients are rejected even with the right token
    assert remote.get("/api/mobile/info", headers=token_headers).status_code == 403
    assert remote.get("/api/mobile/ping").status_code == 403

    # static app and ping are anonymous on the LAN
    page = local.get("/m/")
    assert page.status_code == 200
    assert "StoryLoom" in page.text and "app.js" in page.text
    bare = local.get("/m")
    assert bare.status_code in (302, 307)
    assert bare.headers["location"].startswith("/m/")
    root = local.get("/?token=abc")
    assert root.status_code in (302, 307)
    assert root.headers["location"] == "/m/?token=abc"

    # image generation, local image and backup routes are not mounted
    for path in ("/api/images", "/api/images/1/file", "/api/images/jobs/x", "/api/backup"):
        assert local.get(path, headers=token_headers).status_code == 404, path
    assert local.post("/api/images/generate", headers=token_headers, json={}).status_code == 404
    assert local.post("/api/setup/test/image", headers=token_headers, json={}).status_code == 404
    # no docs / openapi
    assert local.get("/openapi.json").status_code == 404
    assert local.get("/docs").status_code == 404


# ---------------------------------------------------------------------------
# reused routes + notify
# ---------------------------------------------------------------------------
def test_reused_article_character_relation_routes_and_notify(runtime, service, client, headers):
    r = client.post(
        "/api/articles",
        headers=headers,
        json={"title": "手机文章", "content": "第一段 <b>加粗</b>", "format": "markdown"},
    )
    assert r.status_code == 201
    aid = r.json()["id"]
    assert "articles" in service.notified
    service.notified.clear()

    r = client.patch(
        f"/api/articles/{aid}",
        headers=headers,
        json={"title": "手机文章 2", "content": "更新 <i>斜体</i>"},
    )
    assert r.status_code == 200 and r.json()["title"] == "手机文章 2"
    assert service.notified == ["articles"]

    r = client.post(
        f"/api/articles/{aid}/chapters",
        headers=headers,
        json={"title": "第一章", "content": "章节正文"},
    )
    assert r.status_code == 201
    cid = r.json()["id"]
    r = client.patch(
        f"/api/articles/chapters/{cid}", headers=headers, json={"content": "章节正文 2"}
    )
    assert r.status_code == 200 and r.json()["content"] == "章节正文 2"

    detail = client.get(f"/api/articles/{aid}", headers=headers).json()
    assert [c["id"] for c in detail["chapters"]] == [cid]
    library = client.get("/api/mobile/library", headers=headers).json()["items"]
    found = next(item for item in library if item["id"] == aid)
    assert len(found["chapters"]) == 1
    searched = client.get("/api/mobile/library", headers=headers, params={"q": "手机文章"}).json()
    assert searched["items"] and all("手机文章" in item["title"] for item in searched["items"])

    service.notified.clear()
    r = client.post(
        "/api/characters",
        headers=headers,
        json={
            "name": "蓝晞",
            "appearance": "银白长发，琥珀金瞳",
            "outfit": "浅蓝连帽外套",
            "role": "摄影师",
        },
    )
    assert r.status_code == 201
    character = r.json()
    char_id = character["id"]
    assert character["appearance"].startswith("银白")
    assert character["outfit"].startswith("浅蓝")
    assert "characters" in service.notified
    service.notified.clear()
    r = client.patch(
        f"/api/characters/{char_id}",
        headers=headers,
        json={"appearance": "新长相", "outfit": "新服装"},
    )
    assert r.status_code == 200
    assert r.json()["appearance"] == "新长相" and r.json()["outfit"] == "新服装"
    assert service.notified == ["characters"]

    other = client.post("/api/characters", headers=headers, json={"name": "蓝晓"}).json()["id"]
    service.notified.clear()
    r = client.post(
        "/api/characters/relations",
        headers=headers,
        json={
            "source_id": char_id,
            "target_id": other,
            "label": "双胞胎妹妹",
            "detail": "长得一样",
        },
    )
    assert r.status_code == 201
    rel = r.json()
    assert "relations" in service.notified
    rid = rel["id"]
    r = client.patch(f"/api/characters/relations/{rid}", headers=headers, json={"label": "妹妹"})
    assert r.status_code == 200 and r.json()["label"] == "妹妹"
    network = client.get("/api/characters/network", headers=headers).json()
    assert len(network["nodes"]) >= 2 and len(network["edges"]) == 1
    assert client.delete(f"/api/characters/relations/{rid}", headers=headers).status_code == 204
    assert client.delete(f"/api/articles/{aid}", headers=headers).status_code == 204


def test_promptlab_generate_never_creates_images(runtime, service, client, headers):
    styles = client.get("/api/promptlab/styles", headers=headers).json()["items"]
    assert styles
    r = client.post(
        "/api/promptlab/generate",
        headers=headers,
        json={
            "source": "蓝晞走进雨夜的站台。",
            "style_id": styles[0]["id"],
            "scene_count": 1,
            "width": 1024,
            "height": 1024,
            "create_image": True,
        },
    )
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["create_image"] == 0
    assert run["items"]
    item = run["items"][0]
    r = client.patch(
        f"/api/promptlab/items/{item['id']}",
        headers=headers,
        json={"positive_en": "edited positive", "negative_en": "low quality"},
    )
    assert r.status_code == 200 and r.json()["positive_en"] == "edited positive"
    exported = client.get(
        f"/api/promptlab/runs/{run['id']}/export?format=txt&english_only=true", headers=headers
    )
    assert exported.status_code == 200 and "edited positive" in exported.text
    runs = client.get("/api/promptlab/runs", headers=headers).json()["items"]
    assert any(row["id"] == run["id"] for row in runs)
    # promptlab writes are mapped to the "prompts" domain
    assert "prompts" in service.notified


def test_writing_sse_route_works(client, headers):
    r = client.post(
        "/api/writing/generate",
        headers=headers,
        json={"mode": "continue", "text": "夜色很深。", "stream": True},
    )
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    assert "event: delta" in r.text
    assert "event: done" in r.text


# ---------------------------------------------------------------------------
# agent: disabled tools
# ---------------------------------------------------------------------------
class ForcedToolProvider(LLMProvider):
    """Ignores the tool list and insists on calling generate_images."""

    def __init__(self) -> None:
        self.tool_names_seen: list[list[str]] = []

    async def health(self) -> dict[str, Any]:
        return {"ok": True}

    async def list_models(self) -> list[str]:
        return []

    async def chat(self, messages, *, stream=True, max_tokens=None, timeout=None):  # type: ignore[override]
        return ""

    async def chat_json(self, messages, schema):  # type: ignore[override]
        return {}

    async def chat_tools(self, messages, tools, *, on_delta=None):  # type: ignore[override]
        self.tool_names_seen.append([str(t["function"]["name"]) for t in tools])
        if len(self.tool_names_seen) == 1:
            return ChatResult(
                content="",
                tool_calls=[ToolCall(id="c1", name="generate_images", arguments={"run_id": 1})],
            )
        return ChatResult(content="好的，已跳过绘图。", tool_calls=[])


def test_agent_schemas_hide_disabled_tools(runtime, service, client, headers):
    mobile_agent = AgentService(
        runtime.database, runtime.config, disabled_tools=MOBILE_DISABLED_TOOLS
    )
    names = {schema["function"]["name"] for schema in mobile_agent._tool_schemas()}
    for disabled in MOBILE_DISABLED_TOOLS:
        assert disabled not in names
    assert {"draft_image_prompts", "read_article", "create_character"} <= names
    assert AgentService(runtime.database, runtime.config)._tool_schemas() is not None
    normal_names = {
        schema["function"]["name"]
        for schema in AgentService(runtime.database, runtime.config)._tool_schemas()
    }
    assert "generate_images" in normal_names
    assert "list_images" in normal_names
    # app state carries the restriction
    app = create_mobile_app(runtime, service=service)
    assert app.state.disabled_tools == MOBILE_DISABLED_TOOLS
    assert app.state.allow_image_generation is False
    # the agent route forwards the restriction only when the state has it
    import storyloom.routes.agent as agent_routes

    captured: dict[str, Any] = {}

    class CaptureAgent:
        def __init__(self, database, config, **kwargs):
            captured.update(kwargs)

    original = agent_routes.AgentService
    agent_routes.AgentService = CaptureAgent  # type: ignore[misc]
    try:
        fake_request = SimpleNamespace(
            app=SimpleNamespace(
                state=SimpleNamespace(
                    database=runtime.database,
                    config=runtime.config,
                    disabled_tools=MOBILE_DISABLED_TOOLS,
                )
            )
        )
        agent_routes.service(fake_request)  # type: ignore[arg-type]
        assert captured["disabled_tools"] == MOBILE_DISABLED_TOOLS
        captured.clear()
        plain_request = SimpleNamespace(
            app=SimpleNamespace(
                state=SimpleNamespace(database=runtime.database, config=runtime.config)
            )
        )
        agent_routes.service(plain_request)  # type: ignore[arg-type]
        assert captured["disabled_tools"] == ()
    finally:
        agent_routes.AgentService = original  # type: ignore[misc]


def test_agent_refuses_forced_disabled_tool(runtime, service):
    session = runtime.agent.create_session("手机端生图测试")
    provider = ForcedToolProvider()
    agent = AgentService(
        runtime.database,
        runtime.config,
        provider=provider,
        disabled_tools=MOBILE_DISABLED_TOOLS,
    )

    async def collect() -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        async for event in agent.stream_reply(session["id"], "帮我画一张插画"):
            events.append(event)
        return events

    events = asyncio.run(collect())
    assert provider.tool_names_seen, "provider was never called"
    offered = [name for call in provider.tool_names_seen for name in call]
    assert "generate_images" not in offered
    assert "draft_image_prompts" in offered
    assert "read_article" in offered
    calls = [event for event in events if event["type"] == "tool_call"]
    assert [call["name"] for call in calls] == ["generate_images"]
    results = [event for event in events if event["type"] == "tool_result"]
    assert results and results[0]["ok"] is False
    assert results[0]["result"] == DISABLED_TOOL_RESULT
    assert any(event["type"] == "delta" and "跳过绘图" in event["text"] for event in events)
    assert any(event["type"] == "done" for event in events)
    # nothing was rendered or saved to the image library
    assert ImageService(runtime.database, runtime.config).list() == []
    # the tool message persisted as a failed (not executed) call
    stored = agent.get_session(session["id"])
    tool_rows = [m for m in stored["messages"] if m["role"] == "tool"]
    assert tool_rows and tool_rows[0]["tool_ok"] is False

    # system prompt addendum only for restricted agents
    mobile_prompt = agent._system_prompt(stored)
    assert "Client restrictions" in mobile_prompt
    assert "generate_images" in mobile_prompt
    normal_prompt = runtime.agent._system_prompt(stored)
    assert "Client restrictions" not in normal_prompt
    assert agent.disabled_tools == frozenset(MOBILE_DISABLED_TOOLS)
    assert runtime.agent.disabled_tools == frozenset()


def test_agent_route_refuses_image_tool_with_demo_provider(runtime, service, client, headers):
    created = client.post("/api/agent/sessions", headers=headers, json={"title": "配图测试"})
    assert created.status_code == 201
    session_id = created.json()["id"]
    r = client.post(
        f"/api/agent/sessions/{session_id}/messages",
        headers=headers,
        json={"content": "给这篇文章配一张插画"},
    )
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    assert "event: done" in r.text
    assert "This tool is disabled on this client." in r.text
    assert "event: tool_result" in r.text
    # the demo agent still reaches draft_image_prompts (allowed), but no image is rendered
    assert runtime.prompts.history(), "draft_image_prompts should still be allowed on mobile"
    assert ImageService(runtime.database, runtime.config).list() == []


# ---------------------------------------------------------------------------
# mobile outfit endpoint
# ---------------------------------------------------------------------------
def test_outfit_endpoint_demo_validation_and_cleanup(runtime, service, client, headers):
    png = base64.b64encode(_png_bytes()).decode("ascii")
    r = client.post(
        "/api/mobile/outfit",
        headers=headers,
        json={
            "character": {"name": "蓝晞", "appearance": "银发"},
            "images": [{"name": "ref.png", "data_base64": png}],
            "use_web": True,
            "hint": "冬季校服",
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body.get("outfit"), str) and body["outfit"].strip()
    assert "uncertainties" in body and "images" in body
    assert not (runtime.data_dir / "mobile_tmp").exists()

    char_id = client.post(
        "/api/characters", headers=headers, json={"name": "蓝晓", "appearance": "银发"}
    ).json()["id"]
    r = client.post(
        "/api/mobile/outfit",
        headers=headers,
        json={"character_id": char_id, "images": [], "use_web": False},
    )
    assert r.status_code == 200 and r.json()["outfit"].strip()

    assert (
        client.post(
            "/api/mobile/outfit",
            headers=headers,
            json={"character_id": 999999, "images": []},
        ).status_code
        == 404
    )
    assert (
        client.post("/api/mobile/outfit", headers=headers, json={"images": []}).status_code == 422
    )
    assert (
        client.post(
            "/api/mobile/outfit",
            headers=headers,
            json={"character": {"name": ""}, "images": []},
        ).status_code
        == 422
    )
    too_many = [{"name": f"r{i}.png", "data_base64": png} for i in range(7)]
    r = client.post(
        "/api/mobile/outfit",
        headers=headers,
        json={"character": {"name": "甲"}, "images": too_many},
    )
    assert r.status_code == 422 and "最多" in r.json()["detail"]

    r = client.post(
        "/api/mobile/outfit",
        headers=headers,
        json={"character": {"name": "甲"}, "images": [{"name": "bad.png", "data_base64": "!!!"}]},
    )
    assert r.status_code == 422
    text_b64 = base64.b64encode(b"plain text is not an image").decode("ascii")
    r = client.post(
        "/api/mobile/outfit",
        headers=headers,
        json={
            "character": {"name": "甲"},
            "images": [{"name": "note.txt", "data_base64": text_b64}],
        },
    )
    assert r.status_code == 415
    # one valid image followed by an invalid one: the temp folder must still be removed
    r = client.post(
        "/api/mobile/outfit",
        headers=headers,
        json={
            "character": {"name": "甲"},
            "images": [
                {"name": "ok.png", "data_base64": png},
                {"name": "bad.png", "data_base64": "!!!"},
            ],
        },
    )
    assert r.status_code == 422
    assert not (runtime.data_dir / "mobile_tmp").exists()


def test_outfit_rejects_oversized_image(runtime, service, client, headers, monkeypatch):
    import storyloom.mobile.routes as mobile_routes

    monkeypatch.setattr(mobile_routes, "OUTFIT_MAX_IMAGE_BYTES", 64)
    big = base64.b64encode(b"x" * 200).decode("ascii")
    r = client.post(
        "/api/mobile/outfit",
        headers=headers,
        json={"character": {"name": "甲"}, "images": [{"name": "big.png", "data_base64": big}]},
    )
    assert r.status_code == 413
    assert "MB" in r.json()["detail"] or "20" in r.json()["detail"]


# ---------------------------------------------------------------------------
# LLM settings
# ---------------------------------------------------------------------------
def test_llm_info_save_masks_key_and_persists_config(runtime, service, client, headers, tmp_path):
    before = client.get("/api/mobile/llm", headers=headers)
    assert before.status_code == 200
    data = before.json()
    assert data["llm"]["provider"] == "demo"
    assert data["llm"]["api_key_configured"] is False
    keys = {entry["key"] for entry in data["presets"]}
    assert {"openai", "deepseek", "anthropic", "ollama", "custom"} <= keys

    saved_keys: list[str] = []
    monkeypatch_attr = runtime
    original_store = monkeypatch_attr.store_api_key
    monkeypatch_attr.store_api_key = saved_keys.append  # type: ignore[method-assign]
    try:
        r = client.post(
            "/api/mobile/llm",
            headers=headers,
            json={
                "provider": "openai_compatible",
                "preset": "deepseek",
                "base_url": "https://api.deepseek.com",
                "model": "deepseek-chat",
                "api_key": "sk-test-secret",
            },
        )
    finally:
        monkeypatch_attr.store_api_key = original_store  # type: ignore[method-assign]
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True and r.json()["saved_key"] is True
    assert saved_keys == ["sk-test-secret"]
    assert "sk-test-secret" not in r.text
    assert r.json()["llm"]["model"] == "deepseek-chat"
    assert r.json()["llm"]["provider"] == "openai_compatible"
    assert r.json()["llm"]["preset"] == "deepseek"

    # live runtime config updated in place
    assert runtime.config.llm.provider == "openai_compatible"
    assert runtime.config.llm.model == "deepseek-chat"
    assert runtime.config.llm.base_url == "https://api.deepseek.com"
    # written to config.toml without the API key
    written = (tmp_path / "config.toml").read_text(encoding="utf-8")
    assert 'model = "deepseek-chat"' in written
    assert "sk-test-secret" not in written
    # the key is never echoed back by the info endpoint
    after = client.get("/api/mobile/llm", headers=headers)
    assert after.status_code == 200
    assert "sk-test-secret" not in after.text
    assert after.json()["llm"]["api_key_configured"] is False
    # /api/settings (reused route) also must not leak a key
    settings = client.get("/api/settings", headers=headers)
    assert settings.status_code == 200 and "sk-test-secret" not in settings.text
    # saving notifies the desktop "settings" domain
    assert "settings" in service.notified


def test_llm_save_validation_keeps_current_config(runtime, service, client, headers):
    r = client.post(
        "/api/mobile/llm",
        headers=headers,
        json={"provider": "bogus", "preset": "custom", "model": "x"},
    )
    assert r.status_code == 422
    r = client.post(
        "/api/mobile/llm",
        headers=headers,
        json={"provider": "openai_compatible", "preset": "deepseek", "base_url": "", "model": ""},
    )
    assert r.status_code == 422
    r = client.post(
        "/api/mobile/llm",
        headers=headers,
        json={"provider": "openai_compatible", "preset": "nope", "base_url": "x", "model": "m"},
    )
    assert r.status_code == 422
    assert runtime.config.llm.provider == "demo"
    assert runtime.config.llm.model == "local-demo"
    assert not (Path(runtime.config.source_path or "")).exists() or "local-demo" not in (
        Path(runtime.config.source_path or "").read_text(encoding="utf-8")
    )


def test_llm_test_and_models_endpoints(runtime, service, client, headers):
    demo = {"provider": "demo", "preset": "custom", "model": "local-demo"}
    r = client.post("/api/mobile/llm/test", headers=headers, json=demo)
    assert r.status_code == 200 and r.json()["ok"] is True
    r = client.post("/api/mobile/llm/models", headers=headers, json=demo)
    assert r.status_code == 200 and r.json()["models"] == ["local-demo"]

    # an unsaved key is only used for the probe and restored afterwards
    env_name = "STORYLOOM_LLM_API_KEY"
    previous = __import__("os").environ.get(env_name)
    failing = {
        "provider": "openai_compatible",
        "preset": "custom",
        "base_url": "http://127.0.0.1:1",
        "model": "test-model",
    }
    r = client.post("/api/mobile/llm/test", headers=headers, json={**failing, "api_key": "sk-temp"})
    assert r.status_code == 502
    assert r.json()["detail"]
    assert __import__("os").environ.get(env_name) == previous
    r = client.post(
        "/api/mobile/llm/models", headers=headers, json={**failing, "api_key": "sk-temp"}
    )
    assert r.status_code == 502
    assert __import__("os").environ.get(env_name) == previous
    # probes never trigger a desktop refresh
    assert "settings" not in service.notified


# ---------------------------------------------------------------------------
# LOFTER adapter (fake service, no browser)
# ---------------------------------------------------------------------------
class FakeLofter:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.release = threading.Event()
        self.fail_list: Exception | None = None
        self.fail_import: Exception | None = None
        self.fail_publish: Exception | None = None
        self.closed = False

    def status(self) -> dict[str, Any]:
        return {
            "available": True,
            "logged_in": True,
            "account": {"nick_name": "测试账号", "blog_name": "测试博客"},
            "browser_running": False,
            "message": "已登录老福特。",
        }

    def open_login(self, timeout: float = 300.0) -> dict[str, Any]:
        self.calls.append(("open_login",))
        self.release.wait(2.0)
        return {"ok": True, "logged_in": True, "account": {"nick_name": "测试账号"}}

    def logout(self) -> dict[str, Any]:
        self.calls.append(("logout",))
        return {"available": True, "logged_in": False, "account": {}, "message": "已退出登录。"}

    def list_drafts(self) -> list[dict[str, Any]]:
        self.calls.append(("list_drafts",))
        if self.fail_list is not None:
            raise self.fail_list
        return [
            {
                "id": "d1",
                "title": "旧草稿",
                "updated_at": "2027-01-01T00:00:00+00:00",
                "kind": "long",
                "word_count": 120,
                "url": "example",
            },
            {
                "id": "d2",
                "title": "新草稿",
                "updated_at": "2027-01-02T00:00:00+00:00",
                "kind": "text",
                "word_count": 30,
            },
        ]

    def import_drafts(self, selected, article_service=None, progress=None):
        ids = [str(item.get("id")) if isinstance(item, dict) else str(item) for item in selected]
        self.calls.append(("import_drafts", ids))
        if self.fail_import is not None:
            raise self.fail_import
        return [
            {
                "remote_id": "d2",
                "title": "新草稿",
                "status": "imported",
                "article_id": 7,
                "error": "",
            },
            {
                "remote_id": "d1",
                "title": "旧草稿",
                "status": "skipped",
                "article_id": 3,
                "error": "",
            },
        ]

    def publish_article(
        self, article_id: int, options: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self.calls.append(("publish_article", article_id, dict(options or {})))
        if self.fail_publish is not None:
            raise self.fail_publish
        return {
            "ok": True,
            "mode": (options or {}).get("mode"),
            "status": "filled",
            "filled": True,
            "title": (options or {}).get("title", ""),
            "tags": ["a", "b"],
            "warnings": ["warn"],
            "error": "",
            "message": "已预填",
            "article_id": article_id,
        }


def test_lofter_adapter_forwards_requests(runtime, service, client, headers):
    fake = FakeLofter()
    original = runtime.lofter
    runtime.lofter = fake
    try:
        status = client.get("/api/mobile/lofter/status", headers=headers)
        assert status.status_code == 200
        body = status.json()
        assert body["available"] is True and body["logged_in"] is True
        assert body["account_name"] == "测试账号"
        assert "login" in body and body["login"]["running"] is False

        login = client.post("/api/mobile/lofter/login", headers=headers)
        assert login.status_code == 200
        assert login.json()["opened"] is True and login.json()["pending"] is True
        assert "message" in login.json()
        assert _wait(lambda: "open_login" in [call[0] for call in fake.calls])
        # while the fake login is still blocked the polling status says running
        running = client.get("/api/mobile/lofter/status", headers=headers).json()
        assert running["login"]["running"] is True
        fake.release.set()
        assert _wait(
            lambda: (
                client.get("/api/mobile/lofter/status", headers=headers).json()["login"]["ok"]
                is True
            )
        )
        done = client.get("/api/mobile/lofter/status", headers=headers).json()
        assert done["login"]["running"] is False and done["login"]["error"] == ""

        drafts = client.get("/api/mobile/lofter/drafts", headers=headers)
        assert drafts.status_code == 200
        items = drafts.json()["items"]
        assert [item["id"] for item in items] == ["d2", "d1"]  # newest first
        assert drafts.json()["total"] == 2

        service.notified.clear()
        imported = client.post(
            "/api/mobile/lofter/drafts/import",
            headers=headers,
            json={"drafts": items},
        )
        assert imported.status_code == 200
        summary = imported.json()
        assert summary["total"] == 2 and summary["imported"] == 1 and summary["skipped"] == 1
        assert summary["failed"] == 0 and summary["updated"] == 0
        assert summary["items"][0]["status"] == "imported"
        assert ("import_drafts", ["d2", "d1"]) in fake.calls
        assert "articles" in service.notified and "lofter" in service.notified

        r = client.post(
            "/api/mobile/lofter/publish",
            headers=headers,
            json={"article_id": 5, "title": "新标题", "tags": "a,b", "mode": "assist"},
        )
        assert r.status_code == 200
        result = r.json()
        assert result["ok"] is True and result["status"] == "filled"
        assert result["warnings"] == ["warn"]
        calls = [call for call in fake.calls if call[0] == "publish_article"]
        assert calls[-1][1] == 5
        assert calls[-1][2] == {
            "mode": "assist",
            "kind": "text",
            "allow_image_placeholders": False,
            "title": "新标题",
            "tags": "a,b",
        }

        logout = client.post("/api/mobile/lofter/logout", headers=headers)
        assert logout.status_code == 200 and logout.json()["logged_in"] is False
    finally:
        runtime.lofter = original


def test_lofter_adapter_maps_errors(runtime, service, client, headers):
    fake = FakeLofter()
    original = runtime.lofter
    runtime.lofter = fake
    try:
        fake.fail_list = LofterNotLoggedInError("老福特尚未登录")
        r = client.get("/api/mobile/lofter/drafts", headers=headers)
        assert r.status_code == 503 and "尚未登录" in r.json()["detail"]

        fake.fail_import = LofterError("浏览器出错了")
        r = client.post(
            "/api/mobile/lofter/drafts/import",
            headers=headers,
            json={"ids": ["d1"]},
        )
        assert r.status_code == 503 and "浏览器出错了" in r.json()["detail"]

        fake.fail_publish = ValueError("标题必须是文本。")
        r = client.post("/api/mobile/lofter/publish", headers=headers, json={"article_id": 1})
        assert r.status_code == 422 and "标题" in r.json()["detail"]

        fake.fail_publish = RuntimeError("boom")
        r = client.post("/api/mobile/lofter/publish", headers=headers, json={"article_id": 1})
        assert r.status_code == 502

        r = client.post("/api/mobile/lofter/drafts/import", headers=headers, json={})
        assert r.status_code == 422
    finally:
        runtime.lofter = original


def test_lofter_unavailable_returns_503(runtime, service, client, headers):
    original = runtime.lofter
    runtime.lofter = None
    try:
        status = client.get("/api/mobile/lofter/status", headers=headers)
        assert status.status_code == 200
        body = status.json()
        assert body["available"] is False and body["logged_in"] is False
        assert body["message"]
        for method, path, payload in (
            ("get", "/api/mobile/lofter/drafts", None),
            ("post", "/api/mobile/lofter/login", None),
            ("post", "/api/mobile/lofter/logout", None),
            ("post", "/api/mobile/lofter/drafts/import", {"ids": ["d1"]}),
            ("post", "/api/mobile/lofter/publish", {"article_id": 1}),
        ):
            if payload is None:
                r = getattr(client, method)(path, headers=headers)
            else:
                r = getattr(client, method)(path, headers=headers, json=payload)
            assert r.status_code == 503, path
            assert "老福特" in r.json()["detail"]
    finally:
        runtime.lofter = original


# ---------------------------------------------------------------------------
# MobileSyncService
# ---------------------------------------------------------------------------
def test_state_file_token_persistence_and_rotation(runtime):
    svc = MobileSyncService(runtime, autostart=False)
    state_path = runtime.data_dir / "mobile_sync.json"
    assert state_path.is_file()
    data = json.loads(state_path.read_text(encoding="utf-8"))
    assert data["port"] == 8787
    assert data["enabled"] is False
    assert data["bind"] == "0.0.0.0"
    token = svc.token
    assert len(token) >= 24 and data["token"] == token

    again = MobileSyncService(runtime, autostart=False)
    assert again.token == token
    assert again.status()["running"] is False

    rotated = svc.regenerate_token()
    assert rotated["token"] != token
    assert rotated["running"] is False
    assert json.loads(state_path.read_text(encoding="utf-8"))["token"] == rotated["token"]
    assert MobileSyncService(runtime, autostart=False).token == rotated["token"]

    status = svc.status()
    for key in (
        "running",
        "host",
        "port",
        "urls",
        "token",
        "lan_ips",
        "clients",
        "last_seen",
        "error",
        "demo",
        "version",
    ):
        assert key in status, key
    assert status["urls"] == []
    assert status["demo"] is True
    assert MOBILE_DISABLED_TOOLS == (
        "generate_images",
        "list_images",
        "inspect_local_image_environment",
        "download_local_image_model",
        "setup_local_image_backend",
        "test_local_image_generation",
    )


def test_notify_callback_failure_is_isolated(runtime):
    def explode(_domain: str) -> None:
        raise RuntimeError("desktop callback failed")

    svc = MobileSyncService(runtime, notify=explode, autostart=False)
    svc.notify_change("articles")  # must not raise
    change = svc.status()["last_change"]
    assert change and change["domain"] == "articles" and change["at"]
    svc.record_client("192.168.1.30")
    status = svc.status()
    assert status["clients"] == 1 and status["last_seen"]


def test_service_start_stop_roundtrip(runtime):
    svc = _loopback_service(runtime)
    runtime.mobile_sync = svc
    assert svc.status()["running"] is False

    started = svc.start()
    port = int(started["port"])
    base = f"http://127.0.0.1:{port}"
    try:
        assert started["running"] is True
        assert started["local_url"].startswith(base + "/m/?token=")
        assert svc.start()["port"] == port  # idempotent

        response = httpx.get(base + "/api/mobile/ping", timeout=5.0)
        assert response.status_code == 200 and response.json()["ok"] is True
        assert httpx.get(base + "/api/mobile/info", timeout=5.0).status_code == 401
        authed = httpx.get(
            base + "/api/mobile/info", headers={TOKEN_HEADER: svc.token}, timeout=5.0
        )
        assert authed.status_code == 200 and authed.json()["features"]["images"] is False
        html = httpx.get(base + "/m/?token=" + svc.token, timeout=5.0)
        assert html.status_code == 200 and "StoryLoom" in html.text

        status = svc.status()
        assert status["running"] is True
        assert status["clients"] >= 1
        assert status["last_seen"]
        persisted = json.loads((runtime.data_dir / "mobile_sync.json").read_text(encoding="utf-8"))
        assert persisted["enabled"] is True
        assert persisted["port"] == port
        assert persisted["bind"] == "127.0.0.1"
    finally:
        stopped = svc.stop()
    assert stopped is True
    assert svc.status()["running"] is False
    with pytest.raises(httpx.HTTPError):
        httpx.get(base + "/api/mobile/ping", timeout=1.0)
    assert svc.stop() is False
    persisted = json.loads((runtime.data_dir / "mobile_sync.json").read_text(encoding="utf-8"))
    assert persisted["enabled"] is False


def test_service_skips_busy_port(runtime):
    blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    blocker.bind(("127.0.0.1", 0))
    blocker.listen(1)
    busy = int(blocker.getsockname()[1])
    svc = MobileSyncService(runtime, autostart=False)
    svc._state["bind"] = "127.0.0.1"
    svc._state["port"] = busy
    svc._save_state()
    try:
        started = svc.start()
        try:
            assert started["running"] is True
            assert started["port"] != busy
            assert 0 < started["port"] - busy <= MOBILE_MAX_PORT_ATTEMPTS
            assert (
                httpx.get(
                    f"http://127.0.0.1:{started['port']}/api/mobile/ping", timeout=5.0
                ).status_code
                == 200
            )
        finally:
            svc.stop()
    finally:
        blocker.close()


def test_service_reports_port_exhaustion(runtime, monkeypatch):
    svc = MobileSyncService(runtime, autostart=False)
    svc._state["bind"] = "127.0.0.1"
    svc._state["port"] = _free_port()
    svc._save_state()
    monkeypatch.setattr("storyloom.mobile.service.MOBILE_MAX_PORT_ATTEMPTS", 0)
    with pytest.raises(RuntimeError) as info:
        svc.start()
    assert "占用" in str(info.value)
    status = svc.status()
    assert status["running"] is False
    assert status["error"]
    assert status["enabled"] is False


def test_service_token_rotation_restarts_when_running(runtime):
    svc = _loopback_service(runtime)
    runtime.mobile_sync = svc
    started = svc.start()
    port = int(started["port"])
    old_token = svc.token
    try:
        rotated = svc.regenerate_token()
        assert rotated["running"] is True
        assert rotated["token"] != old_token
        assert rotated["port"] == port
        # old token rejected, new token accepted
        old = httpx.get(
            f"http://127.0.0.1:{port}/api/mobile/info",
            headers={TOKEN_HEADER: old_token},
            timeout=5.0,
        )
        assert old.status_code == 401
        new = httpx.get(
            f"http://127.0.0.1:{port}/api/mobile/info",
            headers={TOKEN_HEADER: rotated["token"]},
            timeout=5.0,
        )
        assert new.status_code == 200
    finally:
        svc.stop()


# ---------------------------------------------------------------------------
# static mobile app
# ---------------------------------------------------------------------------
STATIC_FILES = ("index.html", "app.js", "core.js", "views-main.js", "views-more.js", "styles.css")


def test_static_frontend_is_self_contained_and_has_no_image_ui(client):
    static_dir = Path(__import__("storyloom.mobile.app", fromlist=["STATIC_DIR"]).STATIC_DIR)
    for name in STATIC_FILES:
        path = static_dir / name
        assert path.is_file(), name
        text = path.read_text(encoding="utf-8")
        assert "http://" not in text and "https://" not in text, name
        assert "//cdn" not in text and "@import" not in text, name
        assert "fonts.googleapis" not in text and "unpkg.com" not in text, name
    index = (static_dir / "index.html").read_text(encoding="utf-8")
    assert '<script type="module" src="app.js">' in index
    assert 'name="viewport"' in index and "viewport-fit=cover" in index
    assert 'id="tabbar"' in index and 'id="view"' in index
    scripts = static_dir.joinpath("views-main.js").read_text(encoding="utf-8")
    more = static_dir.joinpath("views-more.js").read_text(encoding="utf-8")
    core = static_dir.joinpath("core.js").read_text(encoding="utf-8")
    combined = scripts + more + core
    # no image-generation UI: the only promptlab create_image value sent is false
    assert "create_image: false" in more
    assert "create_image: true" not in combined
    assert "/api/images" not in combined
    assert "generate_images" not in combined
    assert "/api/mobile/outfit" in scripts
    assert "appearance" in scripts and "outfit" in scripts
    assert "/api/promptlab/runs/" in more and "/export" in more
    assert "/api/mobile/lofter/" in more
    assert "/api/mobile/llm" in more
    assert "/api/mobile/media" in core

    page = client.get("/m/")
    assert page.status_code == 200
    assert '<main id="view"' in page.text
    script = client.get("/m/app.js")
    assert script.status_code == 200
    assert "StoryLoom" in script.text or "boot" in script.text
    assert client.get("/m/styles.css").status_code == 200
