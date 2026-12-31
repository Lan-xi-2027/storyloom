"""Agent HTTP API and SSE streaming tests."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from storyloom.app import create_app
from tests.test_bootstrap import demo_config


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in text.strip().split("\n\n"):
        name = None
        data = None
        for line in block.splitlines():
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data = json.loads(line[5:].strip())
        if name is not None:
            events.append((name, data or {}))
    return events


def test_agent_session_routes_and_streaming(tmp_path):
    with TestClient(create_app(demo_config(tmp_path))) as client:
        assert client.get("/api/agent/sessions").json() == {"items": []}
        created = client.post("/api/agent/sessions", json={"article_id": 1})
        assert created.status_code == 201
        session = created.json()
        assert session["messages"] == []
        assert session["article_id"] == 1
        session_id = session["id"]
        response = client.post(
            f"/api/agent/sessions/{session_id}/messages",
            json={"content": "给这篇文章配一张插画"},
        )
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        events = parse_sse(response.text)
        names = [name for name, _ in events]
        assert names.count("tool_call") == 5
        assert names.count("tool_result") == 5
        assert "delta" in names
        assert names[-1] == "done"
        assert all(data["ok"] for name, data in events if name == "tool_result")
        changed = {
            data["name"]: data.get("changed") for name, data in events if name == "tool_result"
        }
        assert changed["list_articles"] is None
        assert changed["read_article"] is None
        assert changed["list_style_templates"] is None
        assert changed["draft_image_prompts"] == "prompts"
        assert changed["generate_images"] == "images"
        image_event = next(
            data
            for name, data in events
            if name == "tool_result" and data["name"] == "generate_images"
        )
        assert len(image_event["result"]["images"]) == 2
        assert client.get("/api/images").json()["items"]
        stored = client.get(f"/api/agent/sessions/{session_id}").json()
        assert stored["title"] == "给这篇文章配一张插画"
        assert stored["message_count"] == len(stored["messages"]) == 12
        tool_rows = [message for message in stored["messages"] if message["role"] == "tool"]
        assert tool_rows[0]["tool_name"] == "list_articles"
        assert tool_rows[0]["tool_ok"] is True
        assert isinstance(tool_rows[0]["tool_result"], dict)
        assert isinstance(tool_rows[0]["tool_args"], dict)
        sessions = client.get("/api/agent/sessions").json()["items"]
        assert sessions[0]["id"] == session_id
        assert sessions[0]["message_count"] == 12


def test_agent_session_not_found_validation_and_delete(tmp_path):
    with TestClient(create_app(demo_config(tmp_path))) as client:
        assert client.get("/api/agent/sessions/999").status_code == 404
        assert client.delete("/api/agent/sessions/999").status_code == 404
        assert (
            client.post("/api/agent/sessions/999/messages", json={"content": "hi"}).status_code
            == 404
        )
        assert client.post("/api/agent/sessions", json={"article_id": 999}).status_code == 422
        created = client.post("/api/agent/sessions", json={"title": "手动标题"}).json()
        session_id = created["id"]
        assert created["title"] == "手动标题"
        blank = client.post(f"/api/agent/sessions/{session_id}/messages", json={"content": "   "})
        assert blank.status_code == 200
        events = parse_sse(blank.text)
        assert events[-1][0] == "error"
        assert "must not be empty" in events[-1][1]["message"]
        assert (
            client.post(
                f"/api/agent/sessions/{session_id}/messages", json={"content": ""}
            ).status_code
            == 422
        )
        assert client.delete(f"/api/agent/sessions/{session_id}").status_code == 204
        assert client.get(f"/api/agent/sessions/{session_id}").status_code == 404


def test_agent_message_updates_article_context(tmp_path):
    with TestClient(create_app(demo_config(tmp_path))) as client:
        created = client.post("/api/agent/sessions", json={"title": "t"}).json()
        session_id = created["id"]
        response = client.post(
            f"/api/agent/sessions/{session_id}/messages",
            json={"content": "你好", "article_id": 1},
        )
        assert response.status_code == 200
        events = parse_sse(response.text)
        assert events[-1][0] == "done"
        stored = client.get(f"/api/agent/sessions/{session_id}").json()
        assert stored["article_id"] == 1
        assert stored["messages"][0]["role"] == "user"
        assert stored["messages"][1]["content"]
