"""Web API tests for character profiles and writing references."""

from __future__ import annotations

from fastapi.testclient import TestClient

from storyloom.app import create_app
from tests.test_bootstrap import demo_config


def test_character_api_crud_extract_and_writing(tmp_path):
    with TestClient(create_app(demo_config(tmp_path / "runtime"))) as client:
        created = client.post(
            "/api/characters",
            json={"name": "Mara", "role": "Traveler", "summary": "Waiting for the last train."},
        )
        assert created.status_code == 201, created.text
        character = created.json()
        assert client.get("/api/characters").json()["items"][0]["name"] == "Mara"
        assert client.get("/api/characters?q=Travel").json()["items"]
        patched = client.patch(
            f"/api/characters/{character['id']}", json={"personality": "Quiet and careful"}
        )
        assert patched.status_code == 200
        assert patched.json()["personality"] == "Quiet and careful"
        assert client.get(f"/api/characters/{character['id']}").status_code == 200

        article = client.get("/api/articles").json()["items"][0]
        extracted = client.post("/api/characters/extract", json={"article_id": article["id"]})
        assert extracted.status_code == 201, extracted.text
        assert [item["name"] for item in extracted.json()["items"]] == ["Mara", "The Porter"]
        assert client.post("/api/characters/extract", json={}).status_code == 422

        response = client.post(
            "/api/writing/generate",
            json={
                "mode": "continue",
                "text": "The station waited.",
                "instruction": "@Mara continue the scene",
                "character_ids": [character["id"]],
            },
        )
        assert response.status_code == 200
        assert '"station "' in response.text
        assert "lights" in response.text
        assert "event: done" in response.text

        assert client.delete(f"/api/characters/{character['id']}").status_code == 204
        assert client.get(f"/api/characters/{character['id']}").status_code == 404
        assert client.post("/api/characters", json={"name": ""}).status_code == 422


def test_writing_route_combines_selected_and_mentioned_characters(tmp_path, monkeypatch):
    import storyloom.routes.writing as writing_routes

    captured: dict = {}
    original = writing_routes.writing_messages

    def spy(mode, text, instruction, characters=None):
        captured["characters"] = characters
        return original(mode, text, instruction, characters)

    monkeypatch.setattr(writing_routes, "writing_messages", spy)
    with TestClient(create_app(demo_config(tmp_path / "runtime"))) as client:
        first = client.post("/api/characters", json={"name": "Mara"}).json()
        client.post("/api/characters", json={"name": "Blue"})
        response = client.post(
            "/api/writing/generate",
            json={
                "mode": "continue",
                "text": "The station waited.",
                "instruction": "@Blue keep the tone",
                "character_ids": [first["id"]],
            },
        )
        assert response.status_code == 200
    assert sorted(item["name"] for item in captured["characters"]) == ["Blue", "Mara"]


def test_character_api_batch_extract_selected_and_all(tmp_path):
    with TestClient(create_app(demo_config(tmp_path / "runtime"))) as client:
        articles = client.get("/api/articles").json()["items"]
        assert articles
        selected = client.post(
            "/api/characters/extract-batch", json={"article_ids": [articles[0]["id"]]}
        )
        assert selected.status_code == 200, selected.text
        body = selected.json()
        assert body["articles_total"] == 1
        assert body["articles_failed"] == 0
        assert [item["name"] for item in body["items"]] == ["Mara", "The Porter"]

        everything = client.post("/api/characters/extract-batch", json={})
        assert everything.status_code == 200, everything.text
        assert everything.json()["articles_total"] == len(articles)

        assert (
            client.post("/api/characters/extract-batch", json={"article_ids": []}).status_code
            == 422
        )
        missing = client.post("/api/characters/extract-batch", json={"article_ids": [999999]})
        assert missing.status_code == 200
        assert missing.json()["articles_total"] == 0
        assert missing.json()["missing"] == [999999]
